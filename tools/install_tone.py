"""Install the local OpenVoice engine and a numeric tone profile from short speech excerpts."""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zlib
import numpy as np
import onnxruntime as ort

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from dot.tone import RATE, extract, spectrogram

HOME = Path("D:/SherpaONNX-TTS/openvoice")
MODEL = ("https://huggingface.co/seasonstudio/openvoice_tone_clone_onnx/resolve/"
         "abb763f5399bed4a70b79f65915259f285b1956b/")
WEIGHTS = {"tone_clone_model.onnx": "ea01c404712bc208694f79613488212e8cb7ad171c58361c22b645ca8b380197",
           "tone_color_extract_model.onnx": "a90ce9048c8ad43ef3ebeb15ea5a1837ffa28669d61d78f749ccc2a648710747"}
ARCHIVE = ("https://huggingface.co/datasets/mortal9826/VoxCeleb2-test-data/resolve/"
           "50ece5fc887f7ca39c41503534e70a3368386f5b/vox2_test_aac.zip")
# ZIP local-header offsets, compressed sizes and the SHA-256 of each short interview excerpt.
CLIPS = {
    "00023": (668905138, 69555, "4548e1314ef8a4a3ce7a915d57d5ca0664e089f47c7b5c29338dbcf58ca78d23"),
    "00025": (668781234, 82771, "1bc60c855fa597fe2fb4d0d516edbbb1ecb45c6d2be1baad9e7485a3a2aef72c"),
    "00034": (669194130, 107523, "8b0bbf600929ddcc6ac34b30fe465eba8174859f87670864c269d0348d2932ba"),
    "00037": (668648311, 83093, "b012c3eb96cc6494cd60ea01a2a13160c7f75ec24a78dd3359ed386ee876ce61"),
}


def model(name, digest):
    dest = HOME / name
    tmp = dest.with_suffix(".part")
    if not dest.is_file():
        with urllib.request.urlopen(MODEL + name, timeout=120) as src, tmp.open("wb") as out:
            shutil.copyfileobj(src, out)
    with (dest if dest.exists() else tmp).open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Unexpected model checksum for {name}")
    if not dest.exists():
        tmp.replace(dest)


def clip(name):
    offset, n, digest = CLIPS[name]
    cached = BASE / ".work/vox" / (name + ".m4a")
    if cached.is_file():
        data = cached.read_bytes()
    else:
        end = offset + n + 511
        req = urllib.request.Request(ARCHIVE + f"?download=true&rangeStart={offset}",
                                     headers={"Range": f"bytes={offset}-{end}"})
        with urllib.request.urlopen(req, timeout=45) as r:
            if r.status != 206 or r.headers.get("Content-Range") != f"bytes {offset}-{end}/2594018146":
                raise ValueError("Partial HTTP response required")
            block = r.read(n + 512)
        length, extra = struct.unpack_from("<HH", block, 26)
        if block[:4] != b"PK\x03\x04" or block[30:30+length].decode() != f"aac/id04862/4r-u7YAGLoA/{name}.m4a":
            raise ValueError("Incorrect archive member")
        start = 30 + length + extra
        data = zlib.decompress(block[start:start+n], -15)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Reference checksum mismatch")
    return data


def portable_graph():
    """Unfuse CPU-specific ORT kernels so the same decoder runs on CUDA and CPU."""
    import onnx
    src = HOME / "tone_clone_model.onnx"
    graph = onnx.load(src)
    nodes = []
    for i, node in enumerate(graph.graph.node):
        if node.domain != "com.microsoft" or node.op_type != "FusedConv":
            nodes.append(node)
            continue
        attrs = {a.name: onnx.helper.get_attribute_value(a) for a in node.attribute}
        activation = attrs.pop("activation").decode()
        params = attrs.pop("activation_params", [])
        if activation not in ("LeakyRelu","Tanh") or len(node.input) > 3:
            raise ValueError("Unexpected fused convolution")
        temp = f"dot_convolution_{i}"
        nodes.append(onnx.helper.make_node("Conv", list(node.input), [temp], name=temp, **attrs))
        kwargs = {"alpha":float(params[0])} if activation == "LeakyRelu" else {}
        nodes.append(onnx.helper.make_node(activation, [temp], list(node.output), name=node.name, **kwargs))
    del graph.graph.node[:]
    graph.graph.node.extend(nodes)
    onnx.checker.check_model(graph)
    tmp = HOME / "portable.onnx.part"
    onnx.save(graph, tmp)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    rng = np.random.default_rng(42)
    args = {"audio": rng.random((1,513,81), dtype=np.float32), "audio_length": np.array([81], np.int64),
            "src_tone": rng.random((1,256,1), dtype=np.float32), "dest_tone": rng.random((1,256,1), dtype=np.float32),
            "tau": np.zeros(1, np.float32)}
    def run(path):
        sess = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        return sess.run([sess.get_outputs()[0].name], args)[0]
    old, new = run(src), run(tmp)
    error = float(np.max(np.abs(old-new)))
    if not error < .0005:
        raise ValueError(f"OpenVoice conversion mismatch: {error}")
    tmp.replace(HOME / "portable.onnx")
    print("Maximum decoder difference", error)


def main():
    HOME.mkdir(exist_ok=True, parents=True)
    for name, digest in WEIGHTS.items():
        model(name, digest)
    portable_graph()
    ffmpeg = sys.argv[1] if len(sys.argv)>1 else shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Supply the path of ffmpeg.exe as the first argument")
    sess = ort.InferenceSession(str(HOME / "tone_color_extract_model.onnx"), providers=["CPUExecutionProvider"])
    embeddings = []
    for key in CLIPS:
        # M4A metadata may follow the sound data, so FFmpeg needs a seekable input.
        (BASE / ".work").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BASE / ".work") as d:
            path = Path(d) / "reference.m4a"
            path.write_bytes(clip(key))
            pcm = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path),
                                  "-vn", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "pipe:1"],
                                 check=True, stdout=subprocess.PIPE).stdout
        x = np.frombuffer(pcm,"<i2").astype(np.float32)/32768.
        if len(x) < 3*RATE or len(x) > 20*RATE:
            raise ValueError("Unexpected speech clip length")
        embeddings.append(extract(sess, spectrogram(x, RATE)))
    avg = np.mean(embeddings, axis=0)
    if not np.isfinite(avg).all():
        raise ValueError("Invalid reference")
    np.save(HOME / "kobe.npy", avg, allow_pickle=False)
    print("Verified OpenVoice models and installed personal tone profile", avg.shape)


if __name__ == "__main__":
    main()
