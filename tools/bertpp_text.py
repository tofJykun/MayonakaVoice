"""Export the 14 hidden layers used by BertVITS2pp (ModernBERT hidden_states[-3]).

Weights are read from a pinned, memory-mapped safetensors file. Use row-wise
embedding/linear quantization and a streaming protobuf writer on 16 GB hosts.
No transformers, Hugging Face client or PyTorch is required by the desktop app.
"""
from __future__ import annotations

import argparse
import gc
import json
from pathlib import Path
import shutil
import struct
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["OPENBLAS_NUM_THREADS"] = "1"
from tools.bertpp_assets import WORK, PINS, BERT, check
from dot.runtime import require_memory
from dot.voicepack import checksum, _size
import numpy as np
import onnx
from onnx import TensorProto as T, helper as h, numpy_helper as nh

LAYERS = 14
DEST = WORK/"modern.int8.onnx"


def read_weights():
    item = PINS["bert"]["files"]["model.safetensors"]
    path = check(BERT/"model.safetensors", item)
    with path.open("rb") as stream:
        size = struct.unpack("<Q", stream.read(8))[0]
        if not 1000 < size < 30000:
            raise ValueError("Unexpected safetensors header")
        entries = json.loads(stream.read(size))
    def weight(key):
        record = entries["model."+key+".weight"]
        shape = record["shape"]
        start, end = record["data_offsets"]
        if record["dtype"] != "F32" or end-start != int(np.prod(shape))*4:
            raise ValueError("Invalid tensor "+key)
        return np.memmap(path, dtype="<f4", mode="r", offset=8+size+start, shape=tuple(shape))
    return weight


def write_graph(p):
    nodes = []
    spool = WORK/"weights.part"
    out = spool.open("wb")

    def init(key, val):
        raw = nh.from_array(np.asarray(val), name=key).SerializeToString()
        out.write(b"\x2a"+_size(len(raw)))  # GraphProto.initializer
        out.write(raw)
        return key

    def op(typ, *args, count=1, out=None, **attr):
        tag = "b"+str(len(nodes))
        names = [out or tag] if count == 1 else [tag+"_"+str(j) for j in range(count)]
        nodes.append(h.make_node(typ, list(args), names, name=tag+"_"+typ, **attr))
        return names[0] if count == 1 else names

    def quant(key):
        w = p(key)
        maximum = np.empty(len(w), np.float32)
        packed = np.empty(w.shape, np.int8)
        for a in range(0, len(w), 768):
            b = a+768
            rows = w[a:b]
            if not np.isfinite(rows).all():
                raise ValueError(key)
            scale = np.maximum(np.max(np.abs(rows), axis=1)/127., 1.e-10)
            maximum[a:b] = scale
            packed[a:b] = np.clip(np.rint(rows/scale[:,None]), -127, 127).astype(np.int8)
        return packed, maximum

    def linear(x, key):
        matrix, factors = quant(key)
        # Per-token scales prevent a single large activation in a long
        # phrase from lowering the precision of all other words.
        maximum = op("ReduceMax", op("Abs", x), axes=[1], keepdims=1)
        scale = op("Mul", op("Max", maximum, tiny), reciprocal)
        q = op("Round", op("Div", x, scale))
        a = op("Cast", op("Add", q, bias), to=T.UINT8)
        v = op("MatMulInteger", a, init(key+".q", matrix.T.copy()), midpoint)
        return op("Mul", op("Cast", v, to=T.FLOAT), op("Mul", scale, init(key+".s", factors)))

    def norm(x, key):
        return op("LayerNormalization", x, init(key, p(key)), axis=-1, epsilon=1.e-5)

    def rotate(x, cos, sin):
        a, b = op("Split", x, axis=2, count=2)
        half = op("Concat", op("Neg", b), a, axis=2)
        return op("Add", op("Mul", x, cos), op("Mul", half, sin))

    try:
        table, rescale = quant("embeddings.tok_embeddings")
        ids = op("Gather", init("vocab", table), "tokens", axis=0)
        scales = op("Gather", init("token_scale", rescale[:,None]), "tokens", axis=0)
        del table
        x = norm(op("Mul", op("Cast", ids, to=T.FLOAT), scales), "embeddings.norm")
        shape = init("heads", np.array([-1,16,64], np.int64))
        full = init("merged", np.array([-1,1024], np.int64))
        step = init("scale", np.float32(1./8.))
        tiny = init("tiny", np.float32(1.e-9))
        reciprocal = init("quant_scale", np.float32(1./127.))
        bias = init("bias_u8", np.float32(128.))
        midpoint = init("mid_u8", np.uint8(128))
        half = init("half", np.float32(.5))
        one = init("one", np.float32(1.))
        erf = init("erf", np.float32(.7071067811865476))
        zero = init("axis", np.array([0], np.int64))
        end = op("Shape", "tokens")
        modes = []
        for ordinal, theta in enumerate((160000.,10000.)):
            freq = theta**(-np.arange(0,64,2,dtype=np.float64)/64.)
            terms = np.outer(np.arange(512, dtype=np.float32), np.tile(freq, 2).astype("f"))
            modes.append(tuple(op("Slice", init(f"{key}{ordinal}", arr), zero, end, zero)
                               for key, arr in (("cos", np.cos(terms)), ("sin", np.sin(terms)))))
        for i in range(LAYERS):
            base = f"layers.{i}."
            head = x if not i else norm(x, base+"attn_norm")
            fused = linear(head, base+"attn.Wqkv")
            q, k, v = [op("Transpose", op("Reshape", val, shape), perm=[1,0,2])
                       for val in op("Split", fused, count=3, axis=1)]
            pair = modes[int(i % 3 != 0)]
            q = rotate(q, *pair)
            k = rotate(k, *pair)
            scores = op("Mul", op("MatMul", q, op("Transpose", k, perm=[0,2,1])), step)
            if i % 3:
                scores = op("Add", scores, "local_mask")
            attn = op("MatMul", op("Softmax", scores, axis=-1), v)
            merged = op("Reshape", op("Transpose", attn, perm=[1,0,2]), full)
            x = op("Add", x, linear(merged, base+"attn.Wo"))
            hidden = linear(norm(x, base+"mlp_norm"), base+"mlp.Wi")
            a, b = op("Split", hidden, count=2, axis=1)
            gelu = op("Mul", op("Mul", a, half), op("Add", one, op("Erf", op("Mul", a, erf))))
            x = op("Add", x, linear(op("Mul", gelu, b), base+"mlp.Wo"))
        op("Identity", x, out="hidden")
    finally:
        out.close()
    vi = h.make_tensor_value_info
    graph = h.make_graph(nodes, "MayonakaVoice_ModernBERT",
                         [vi("tokens", T.INT64, ["n"]), vi("local_mask", T.FLOAT, ["n", "n"])],
                         [vi("hidden", T.FLOAT, ["n", 1024])])
    header = onnx.ModelProto(ir_version=9, producer_name="MayonakaVoice")
    header.opset_import.extend([h.make_opsetid("", 17)])
    body = graph.SerializeToString()
    part = DEST.with_suffix(".onnx.part")
    with part.open("wb") as stream, spool.open("rb") as data:
        stream.write(header.SerializeToString())
        stream.write(b"\x3a"+_size(len(body)+spool.stat().st_size))  # ModelProto.graph
        stream.write(body)
        shutil.copyfileobj(data, stream, length=2**20)
    spool.unlink()
    onnx.checker.check_model(str(part))
    part.replace(DEST)
    print("Exported", DEST.name, DEST.stat().st_size, flush=True)


def reference(p, ids, mask):
    """Independent float32 path following the Hugging Face ModernBERT backbone."""
    import torch
    from torch.nn import functional as f
    get = lambda key: torch.from_numpy(np.array(p(key), copy=True))
    norm = lambda x, key: f.layer_norm(x, (1024,), get(key))
    linear = lambda x, key: f.linear(x, get(key))
    x = norm(torch.from_numpy(p("embeddings.tok_embeddings")[ids]), "embeddings.norm")
    for i in range(LAYERS):
        name = f"layers.{i}."
        h = norm(x, name+"attn_norm") if i else x
        fused = linear(h, name+"attn.Wqkv").view(len(ids),3,16,64)
        q, k, v = (a.transpose(0,1) for a in fused.unbind(1))
        base = 10000. if i%3 else 160000.
        phase = torch.outer(torch.arange(len(ids)).float(), 1./(base**(torch.arange(0,64,2)/64.)))
        c, s = phase.repeat(1,2).cos(), phase.repeat(1,2).sin()
        def rot(z):
            a,b = z.chunk(2,-1)
            return z*c+torch.cat((-b,a),-1)*s
        attn = f.scaled_dot_product_attention(rot(q),rot(k),v,
                                                 attn_mask=torch.from_numpy(mask) if i%3 else None)
        x = x+linear(attn.transpose(0,1).reshape(-1,1024),name+"attn.Wo")
        a,b = linear(norm(x, name+"mlp_norm"), name+"mlp.Wi").chunk(2,-1)
        x = x+linear(f.gelu(a)*b, name+"mlp.Wo")
    return x.numpy()


def validate(p):
    import torch
    import onnxruntime as ort
    torch.set_num_threads(3)
    torch.set_num_interop_threads(1)
    torch.set_grad_enabled(False)
    cfg = ort.SessionOptions()
    cfg.intra_op_num_threads = 3
    cfg.inter_op_num_threads = 1
    cfg.add_session_config_entry("session.intra_op.allow_spinning", "0")
    cfg.enable_mem_pattern = False
    reader = ort.InferenceSession(str(DEST), cfg, providers=["CPUExecutionProvider"])
    vocab = json.loads((BERT/"tokenizer.json").read_bytes())["model"]["vocab"]
    results = []
    for phrase in ("今天天气怎么样？", "Hello , what time is it ?", "我正在测试共享的语音合成组件。" * 6):
        tokens = phrase.split() if phrase.isascii() else list(phrase)
        ids = np.array([101]+[vocab.get(k, 100) for k in tokens]+[102], np.int64)
        i = np.arange(len(ids))
        mask = np.where(abs(i[None,:]-i[:,None]) > 64, -1.e4, 0.).astype("f")
        out = reader.run(None, dict(tokens=ids, local_mask=mask))[0]
        expected = reference(p, ids, mask)
        cosine = (out*expected).sum(1)/(np.linalg.norm(out, axis=1)*np.linalg.norm(expected, axis=1))
        if not np.isfinite(cosine).all() or cosine.mean()<.955 or cosine.min()<.75:
            raise ValueError("Unstable semantic context "+str((cosine.min(),cosine.mean())))
        results.append(dict(length=len(ids), worst=round(float(cosine.min()),6), mean=round(float(cosine.mean()),6)))
        print(results[-1], flush=True)
    DEST.with_suffix(".json").write_text(json.dumps(dict(sha256=checksum(DEST), parity=results), indent=2), encoding="utf8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--validate-only", action="store_true")
    ap.add_argument("--export-only", action="store_true")
    args = ap.parse_args()
    require_memory(1100)
    weights = read_weights()
    if not args.validate_only:
        write_graph(weights)
        gc.collect()
    if not args.export_only:
        require_memory(1300)
        validate(weights)
