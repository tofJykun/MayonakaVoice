"""Install and export SoVITS 3.0 for local speech. No PyTorch or executable checkpoints at runtime."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType, MethodType
import warnings

import numpy as np
import torch
import torch.nn.functional as F

BASE = Path(__file__).resolve().parents[1]
ROOT = Path("D:/SherpaONNX-TTS/sovits")
SOURCES = ROOT / "sources"
ARCH = BASE / ".work/svc"
UPSTREAM = ("https://huggingface.co/spaces/YazawaSunrise/so-vits-svc-LoveLive/"
            "resolve/9c5792b0821eb4563663e444ab79d00e78dfee4f/")
MILKY = "https://huggingface.co/sparanoid/milky-green-sovits/resolve/7b95165f227d5260cbd9cb2f8009f137f1a08fe2/"
ASSETS = {
    "milky_green.pth": (MILKY + "3.0_vocals_G_113000.pth?download=true",
                        "d488b669b98028b2103afc6dbe60ac0dfefb5fed5063ba554ceaa29b4eca7db7"),
    "milky_green.json": (MILKY + "config.json",
                         "301c31feced24499f6edac9c5bf0421c04ba6b5a361ad71dd4b37d59d340b7b1"),
    "hubert-soft-0d54a1f4.pt": ("https://github.com/bshall/hubert/releases/download/v0.1/hubert-soft-0d54a1f4.pt",
                                "e82e7d079df05fe3aa535f6f7d42d309bdae1d2a53324e2b2386c56721f4f649"),
}
PINS = {
    "attentions.py": "dc65085d0e5d67da9f7603c98efad1e27eaf42c572f632a58080a5cc0f577f92",
    "commons.py": "d3d6e7777012931e9e643d0ab9b841da67223cdf40e91fb32b208b650962b7a5",
    "model_onnx.py": "279bc4409c21e71025bdc8d1eebd39b992870bc072e1f968ceb3d846443ef424",
    "modules.py": "1cd263022020f85a71fec6a1170551c9e1d48732e7142282495c31b75750e329",
    "hubert/hubert_model_onnx.py": "df8beb342b02c6694f861148962590c8f8dc08e23f3fccff4c70ad899ecbb509",
    "vdecoder/hifigan/env.py": "f5212e8402468ba2b68f79fac906ae48b0762625db368232bbff3bc31fa2b42b",
    "vdecoder/hifigan/models.py": "c5632e360ca6bb007b97153fcebfcebe2e666b6667b52d5f6a639720c9d8a6c8"
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(path, url, digest):
    if not path.exists():
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix(path.suffix + ".part")
        subprocess.run(["curl.exe", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--retry", "4",
                        "--max-time", "1600", "-o", str(tmp), url], check=True)
        if sha(tmp) != digest:
            raise ValueError(f"Invalid download for {path.name}")
        tmp.replace(path)
    if sha(path) != digest:
        raise ValueError(f"Unexpected file, leaving it untouched: {path}")


def prepare():
    for name, (url, digest) in ASSETS.items():
        fetch(SOURCES / name, url, digest)
    for name, digest in PINS.items():
        fetch(ARCH / name, UPSTREAM + name, digest)
    sys.path.insert(0, str(ARCH))
    # Only these two shape helpers are needed from the training/plotting utilities.
    import commons
    sys.modules["vdecoder.hifigan.utils"] = commons
    adapter = ModuleType("utils")
    adapter.f0_to_coarse = lambda x: torch.round(torch.clamp(
        (torch.log1p(x / 700.) - np.log1p(50. / 700.)) * 254. /
        (np.log1p(1100. / 700.) - np.log1p(50. / 700.)) + 1, 1, 255)).long()
    sys.modules["utils"] = adapter


def attention(self, source, **kwargs):
    # TransformerEncoderLayer's fused fast path bakes the trace's sequence length into a reshape.
    x = source
    a = self.self_attn
    qkv = F.linear(x, a.in_proj_weight, a.in_proj_bias)
    q, k, v = qkv.reshape(1, -1, 3, 12, 64).permute(2, 0, 3, 1, 4).unbind(0)
    weights = torch.softmax(torch.matmul(q / 8., k.transpose(-1, -2)), dim=-1)
    out = torch.matmul(weights, v).transpose(1, 2).reshape(1, -1, 768)
    x = self.norm1(x + a.out_proj(out))
    return self.norm2(x + self.linear2(F.gelu(self.linear1(x))))


def make_encoder():
    from hubert.hubert_model_onnx import HubertSoft
    net = HubertSoft()
    state = torch.load(SOURCES / "hubert-soft-0d54a1f4.pt", map_location="cpu", weights_only=True, mmap=True)
    torch.nn.modules.utils.consume_prefix_in_state_dict_if_present(state, "module.")
    net.load_state_dict(state, strict=True)
    net.eval()
    with torch.no_grad():
        test = torch.randn(1, 1, 14400) * .08
        ref = net(test)
        for layer in net.encoder.layers:
            layer.forward = MethodType(attention, layer)
        torch.testing.assert_close(net(test), ref, rtol=.005, atol=2e-4)
    return net


def make_generator():
    from model_onnx import SynthesizerTrn
    from attentions import MultiHeadAttention
    from export_voices import dynamic_attention
    dynamic_attention(MultiHeadAttention)
    cfg = json.loads((SOURCES / "milky_green.json").read_text(encoding="utf-8"))
    net = SynthesizerTrn(641, 56, **cfg["model"])
    weights = torch.load(SOURCES / "milky_green.pth", map_location="cpu", weights_only=True, mmap=True)["model"]
    net.load_state_dict(weights, strict=True)
    net.eval()
    for layer in list(net.modules()):
        if hasattr(layer, "weight_g"):
            torch.nn.utils.remove_weight_norm(layer)
    return net


def export(kind):
    if kind == "hubert":
        model = make_encoder()
        names, out_name = ["source"], "embed"
        axes = {"source": {2: "samples"}, out_name: {1: "frames"}}
        def example(n):
            return (torch.randn(1, 1, n * 320) * .09,)
    else:
        model = make_generator()
        names, out_name = ["units", "lengths", "f0", "sid"], "audio"
        axes = {"units": {1: "frames"}, "f0": {1: "frames"}, "audio": {2: "samples"}}
        def example(n):
            return (torch.randn(1, n, 256), torch.LongTensor([n]), torch.full((1, n), 220.), torch.LongTensor([0]))
    dest = ROOT / (kind + ".onnx")
    stage = dest.with_suffix(".partial.onnx")
    with torch.no_grad():
        torch.onnx.export(model, example(54), str(stage), opset_version=17,
                          input_names=names, output_names=[out_name], dynamo=False,
                          dynamic_axes=axes, do_constant_folding=True, verbose=False)
    print("Exported", kind, stage.stat().st_size, flush=True)


def verify(kind):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    dest = ROOT / (kind + ".onnx")
    stage = dest.with_suffix(".partial.onnx")
    net = ort.InferenceSession(str(stage), opts, providers=["CPUExecutionProvider"])
    rng = np.random.default_rng(142)
    for n in (39, 113, 216):
        if kind == "hubert":
            inputs = {"source": rng.standard_normal((1, 1, n * 320), dtype=np.float32) * .1}
            expected = (1, n, 256)
        else:
            inputs = {"units": rng.standard_normal((1, n, 256), dtype=np.float32),
                      "lengths": np.array([n], np.int64), "f0": np.full((1, n), 210., np.float32),
                      "sid": np.array([0], np.int64)}
            expected = (1, 1, n * 320)
        value = net.run(None, inputs)[0]
        if not np.isfinite(value).all() or value.shape != expected or np.max(np.abs(value)) < .0001:
            raise RuntimeError(f"Bad {kind} output: {value.shape}, expected {expected}")
    del net
    stage.replace(dest)
    meta = {"sha256": sha(dest), "sources": {k: v[1] for k, v in ASSETS.items()}}
    dest.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print("Verified", kind, meta["sha256"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="*", default=["hubert", "milky_green"])
    args = parser.parse_args()
    torch.set_num_threads(4)
    warnings.filterwarnings("ignore", category=torch.jit.TracerWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    prepare()
    for key in args.models:
        if key not in ("hubert", "milky_green"):
            raise ValueError(key)
        export(key)
        verify(key)
