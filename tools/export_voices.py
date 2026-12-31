"""Convert locally verified F0 RVC v2 checkpoints using the upstream MIT exporter architecture."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import warnings
import numpy as np
import torch
import onnxruntime as ort

BASE = Path(__file__).resolve().parents[1]
SRC = BASE / ".work/rvc"
ROOT = Path("D:/SherpaONNX-TTS/rvc")
REV = "9f2f0559e6932c10c48642d404e7d2e771d9db43"
MODULES = {
    "attentions": "00DB52696BAA1FDCCEA9DD4FBB5E85C709094CAC41945B335B11045AB515ABC2",
    "commons": "20F84C84A27B64A2BAE8950086EBA002E46A2175455DBDCEC9535522B121631F",
    "models_onnx": "85329CA452DF25927620041CFD5B6B6E305ED0CA3AD6F2F1562A5A34E869EF50",
    "modules": "3DA3497C3A1DBF257609C9BEC9383AF9E92B56566DF7806A5643F3A417B25349",
    "transforms": "FB0D3320ADF32CA0EAA44DD56E8922927F77EC3DD45C775E10C3DA1704072C6A",
}


def prepare():
    for name, checksum in MODULES.items():
        rel = "infer/lib/infer_pack/" + name + ".py"
        path = SRC / rel
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://raw.githubusercontent.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/{REV}/{rel}"
            subprocess.run(["curl.exe", "-fsSL", "--retry", "3", "-o", str(path), url], check=True)
        if hashlib.sha256(path.read_bytes()).hexdigest().upper() != checksum:
            raise ValueError(f"Unexpected exporter module: {name}")
    sys.path.insert(0, str(SRC))
    from infer.lib.infer_pack.attentions import MultiHeadAttention
    dynamic_attention(MultiHeadAttention)


def dynamic_attention(MultiHeadAttention):
    # Do not trace int(length) from the upstream padding code as a constant.
    def absolute(self, x):
        b, h, n, _ = x.shape
        flat = torch.nn.functional.pad(x, (0, 1)).reshape(b, h, -1)
        flat = torch.cat((flat, torch.zeros_like(x[:, :, 0, :n-1])), dim=2)
        return flat.reshape(b, h, n + 1, 2 * n - 1)[:, :, :n, n-1:]

    def relative(self, x):
        b, h, n, _ = x.shape
        pad = torch.zeros_like(x[:, :, :, 1:])
        flat = torch.cat((x, pad), dim=3).reshape(b, h, -1)
        flat = torch.cat((torch.zeros_like(x[:, :, 0, :]), flat), dim=2)
        return flat.reshape(b, h, n, 2 * n)[:, :, :, 1:]

    MultiHeadAttention._relative_position_to_absolute_position = absolute
    MultiHeadAttention._absolute_position_to_relative_position = relative


def export(path, out_root=ROOT):
    from infer.lib.infer_pack.models_onnx import SynthesizerTrnMsNSFsidM
    data = torch.load(path, weights_only=True, map_location="cpu")
    if not data.get("f0") or data.get("version") != "v2":
        raise ValueError(f"Requires RVC v2 F0: {path.name}")
    cfg = data["config"]
    cfg[-3] = int(data["weight"]["emb_g.weight"].shape[0])
    net = SynthesizerTrnMsNSFsidM(*cfg, is_half=False, version="v2")
    diff = net.load_state_dict(data["weight"], strict=False)
    missing = [k for k in diff.missing_keys if not k.startswith("enc_q.")]
    if missing:
        raise ValueError(f"Missing layers: {missing[:5]}")
    net.eval()
    # The 2.2 exporter predates the reverse layer's (audio, logdet) return type.
    for flow in net.flow.flows:
        flow.register_forward_hook(lambda _m, _x, y: y[0] if isinstance(y, tuple) else y)
    for module in list(net.modules()):
        if hasattr(module, "weight_g"):
            torch.nn.utils.remove_weight_norm(module)

    def inputs(n):
        return (torch.randn(1, n, 768), torch.LongTensor([n]), torch.randint(5, 255, (1, n)),
                torch.full((1, n), 220.), torch.LongTensor([0]), torch.randn(1, 192, n))

    out_root.mkdir(exist_ok=True, parents=True)
    tmp = out_root / (path.stem + ".partial.onnx")
    params = ["phone", "phone_lengths", "pitch", "pitchf", "ds", "rnd"]
    axes = {k: {1: "frames"} for k in ("phone", "pitch", "pitchf")}
    axes.update(rnd={2: "frames"}, audio={2: "samples"})
    with torch.no_grad():
        torch.onnx.export(net, inputs(64), str(tmp), input_names=params, output_names=["audio"],
                          dynamic_axes=axes, opset_version=17, dynamo=False, verbose=False,
                          do_constant_folding=True)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    ort_model = ort.InferenceSession(str(tmp), opts, providers=["CPUExecutionProvider"])
    for length in (43, 107):
        audio = ort_model.run(None, {k: v.numpy() for k, v in zip(params, inputs(length))})[0]
        if not np.isfinite(audio).all() or audio.size != length * (cfg[-1] // 100):
            raise ValueError(f"Invalid output: {audio.shape} for {length} frames")
    del ort_model
    final = out_root / (path.stem + ".onnx")
    tmp.replace(final)
    meta = {"sample_rate": cfg[-1], "speaker": 0, "version": "v2",
            "sha256": hashlib.sha256(final.read_bytes()).hexdigest()}
    final.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print("Exported", path.name, meta, flush=True)
    return final


if __name__ == "__main__":
    prepare()
    torch.set_num_threads(4)
    warnings.filterwarnings("ignore", category=torch.jit.TracerWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    targets = sys.argv[1:] or sorted(p.stem for p in (ROOT / "sources").glob("*.pth"))
    for key in targets:
        export(ROOT / "sources" / (key + ".pth"))
