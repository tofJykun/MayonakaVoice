"""Differentiable OpenVoice reference features for offline adaptation only.

Use the installed model's exact, checksum-pinned weights. Compare to the ONNX
encoder before training and reserve CAM++ for independent diagnostics.
"""
from hashlib import sha256
from pathlib import Path
import math

import numpy as np
import onnx
import torch
from torch import nn
from torch.nn import functional as F

ENCODER = "a90ce9048c8ad43ef3ebeb15ea5a1837ffa28669d61d78f749ccc2a648710747"


class ToneLoss(nn.Module):
    def __init__(self, path):
        super().__init__()
        path = Path(path)
        if sha256(path.read_bytes()).hexdigest() != ENCODER:
            raise ValueError("Unrecognized OpenVoice feature model")
        graph = onnx.load(path).graph
        tensors = {w.name: torch.from_numpy(onnx.numpy_helper.to_array(w).copy()) for w in graph.initializer}
        self.norm = nn.LayerNorm(513)
        self.proj = nn.Linear(128, 256)
        self.gru = nn.GRU(1152, 128, batch_first=True)
        self.convs = nn.ModuleList()
        with torch.no_grad():
            for k, module in (("layernorm", self.norm), ("proj", self.proj)):
                for name, param in module.named_parameters():
                    param.copy_(tensors[f"model.ref_enc.{k}.{name}"])
            for node in graph.node:
                if node.op_type == "FusedConv":
                    w, b = (tensors[key] for key in node.input[1:])
                    layer = nn.Conv2d(w.size(1), w.size(0), 3, stride=2, padding=1)
                    layer.weight.copy_(w)
                    layer.bias.copy_(b)
                    self.convs.append(layer)
                if node.op_type == "GRU":
                    w, r, b = (tensors[key][0] for key in node.input[1:4])
                    # ONNX gates z,r,h and Torch gates r,z,h.
                    for param, val in zip(self.gru.parameters(), (w, r, *b.chunk(2))):
                        z, reset, h = val.chunk(3)
                        param.copy_(torch.cat((reset,z,h)))
        self.register_buffer("window", torch.hann_window(1024))
        self.requires_grad_(False)
        self.eval()
        self._check(path)

    def _check(self, path):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads=1
        session = ort.InferenceSession(str(path),options,providers=["CPUExecutionProvider"])
        for n in (69, 192):
            x = np.random.default_rng(n).random((1, n, 513),dtype="f")
            golden = session.run(None, {"input":x})[0]
            recovered = self.features(torch.from_numpy(x)).numpy()
            np.testing.assert_allclose(recovered, golden, atol=3.e-5, rtol=1.e-4)

    def features(self, x):
        x = self.norm(x[:,None,:,:])
        for layer in self.convs:
            x = F.relu(layer(x))
        x = x.transpose(1,2).flatten(2)
        _, state = self.gru(x)
        return self.proj(state[-1])

    def forward(self, y):
        # Windowed-sinc resampling permits gradients w.r.t. 32 kHz audio.
        a = resample(y[:,320:-320])
        f = torch.stft(F.pad(a,(384,384), mode="reflect"), 1024, hop_length=256,
                       window=self.window, center=False, return_complex=True)
        return F.normalize(self.features(torch.sqrt(f.abs().square()+1.e-6).transpose(1,2)),dim=1)


def resample(x):
    n = x.shape[1]
    cutoff = 22050./32000*.95
    middle = torch.arange(math.floor(n * 22050/32000), dtype=torch.float64) * (32000/22050.)
    grid = torch.floor(middle)[:,None] + torch.arange(-11,13)[None,:]
    delta = grid-middle[:,None]
    kernel = cutoff * torch.sinc(delta*cutoff)*(.5+.5*torch.cos(math.pi*delta/12.))
    kernel = (kernel/kernel.sum(dim=1,keepdim=True)).float()
    return (x[:,grid.long().clamp(0,n-1)]*kernel[None,:,:]).sum(2)


def training_centroid(folder, rows, encoder):
    """Center only the training split, with equal weight for each source session."""
    from collections import defaultdict
    groups = defaultdict(list)
    with torch.no_grad():
        for r in rows:
            name = r["source"]
            if r["split"] != "train" or len(groups[name]) >= 4:
                continue
            with np.load(folder/(r["pcm"]+".prior"), allow_pickle=False) as data:
                x = torch.from_numpy(data["wave"].astype("f")/32767.)
                mid = x.numel()//2
                seg = x[max(0,mid-56000):mid+56000]
                groups[name].append(encoder(seg[None])[0])
        centers = torch.stack([torch.stack(v).mean(dim=0) for v in groups.values()])
        return F.normalize(centers.mean(0,keepdim=True),dim=1)
