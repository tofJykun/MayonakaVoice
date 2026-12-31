"""Export a pinned single-speaker BertVITS2pp model. No training or reference audio extraction."""
from __future__ import annotations

import argparse
import gc
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ["OPENBLAS_NUM_THREADS"] = "1"
from tools.bertpp_assets import WORK, PINS, prepare, check
from dot.voicepack import checksum
from dot.runtime import require_memory
import numpy as np
import torch
from torch import nn
from torch.nn.utils import parametrize


class PortableNorm(nn.Module):
    def __init__(self, old):
        super().__init__()
        self.weight = old.weight
        self.eps = float(old.eps)

    def forward(self, x):
        return x * torch.rsqrt(x.square().mean(-1, keepdim=True) + self.eps) * self.weight


def simplify(parent):
    for key, layer in list(parent.named_children()):
        if isinstance(layer, nn.RMSNorm):
            setattr(parent, key, PortableNorm(layer))
        else:
            if parametrize.is_parametrized(layer, "weight"):
                parametrize.remove_parametrizations(layer, "weight", leave_parametrized=True)
            simplify(layer)


def load_module(layer, folder, weights):
    subset = {k.removeprefix(folder+"."): t for k,t in weights.items() if k.startswith(folder+".")}
    layer.load_state_dict(subset, strict=True, assign=True)
    return layer.eval()


class Duration(nn.Module):
    """A single float output holds mean, log std and the duration estimate."""
    def __init__(self, config, weights):
        super().__init__()
        from models.text_encoder import TextEncoder, TextEncoderConfig
        from models.duration_predictor import MixedDurationPredictor, StochasticDurationPredictorConfig
        self.register_buffer("speaker", weights["speaker_encoder.embedding.weight"][:1].unsqueeze(-1).contiguous())
        self.text = load_module(TextEncoder(TextEncoderConfig(**config["text_encoder"])), "enc_p", weights)
        duration = MixedDurationPredictor(StochasticDurationPredictorConfig(**config["duration_predictor"]))
        # An inference-only checkpoint omits the posterior training branch.
        # Retain strict loading for every parameter used during synthesis.
        del duration.sdp.post_pre, duration.sdp.post_encoder, duration.sdp.post_flows
        self.dp = load_module(duration, "dp", weights)

    def forward(self, phones, bert, noise):
        lengths = torch.ones_like(phones).sum(1)
        hidden, mean, logdev, mask = self.text(phones, lengths, bert, self.speaker)
        deterministic = self.dp.dp(hidden, mask, self.speaker)
        used = mask.to(dtype=torch.bool)
        context = self.dp.sdp.conditioner(hidden, used, self.speaker)
        sampled, _ = self.dp.sdp.flows(noise, used, context, reverse=True)
        return torch.cat((mean, logdev, (deterministic+sampled[:, :1])*.5), dim=1)


class Decoder(nn.Module):
    def __init__(self, config, weights):
        super().__init__()
        from models.flow import Flow, FlowConfig
        from models.generator import Generator, GeneratorConfig
        self.register_buffer("speaker", weights["speaker_encoder.embedding.weight"][:1].unsqueeze(-1).contiguous())
        self.flow = load_module(Flow(FlowConfig(**config["flow"])), "flow", weights)
        self.dec = load_module(Generator(GeneratorConfig(**config["generator"])), "dec", weights)

    def forward(self, latent):
        mask = torch.ones_like(latent[:, :1, :])
        out = self.flow(latent, mask, self.speaker, reverse=True)
        return self.dec(out, self.speaker)


def read(path, title, part):
    info = PINS["finetuned"]["files"][title+".pt"]
    if not path.resolve().is_relative_to((ROOT/".work").resolve()):
        raise ValueError("Use a private, verified local checkpoint")
    check(path, info)
    state = torch.load(path, map_location="cpu", weights_only=True, mmap=True)
    weights = state["generator"]
    config = state["model_config"]
    if (not state["inference_only"] or state["audio_config"]["sample_rate"] != 44100
            or state["audio_config"]["hop_length"] != 512 or config["text_encoder"]["n_vocab"] != 735
            or config["speaker_encoder"]["num_speakers"] != 1
            or not all(isinstance(x,torch.Tensor) and x.dtype==torch.float32 for x in weights.values())):
        raise ValueError("Unsupported checkpoint")
    prepare()
    module = (Duration if part == "duration" else Decoder)(config, weights).eval()
    return module, info["sha256"]


def export_module(path, title, output, part):
    require_memory(1600 if part == "decoder" else 950)
    rng = torch.Generator().manual_seed(392)
    module, digest = read(path, title, part)
    if part == "duration":
        def sample(n):
            return (torch.randint(0, 735, (1,n), generator=rng), torch.randn(1,n,1024,generator=rng),
                    torch.randn(1,2,n,generator=rng)*.8)
        axes = {"phones": {1: "n"}, "bert": {1: "n"}, "noise": {2: "n"}, "prior": {2: "n"}}
        sizes = (9, 33, 71)
    else:
        def sample(n):
            return (torch.randn(1,192,n,generator=rng)*.37,)
        axes = {"latent": {2: "n"}, "waveform": {2: "samples"}}
        sizes = (11, 34, 59)
    tests = [sample(n) for n in sizes]
    oracle = [(tuple(x.numpy() for x in xs), module(*xs).numpy()) for xs in tests]
    simplify(module)
    names = list(axes)
    for xs, (_, ref) in zip(tests,oracle):
        delta = np.max(np.abs(module(*xs).numpy()-ref))
        if not np.isfinite(delta) or delta>.003:
            raise ValueError("Incompatible operator substitution "+str(delta))
    print("Exporting", part, sum(p.numel() for p in module.parameters()), flush=True)
    torch.onnx.export(module, tests[0], str(output), input_names=names[:-1], output_names=names[-1:],
                      dynamic_axes=axes, opset_version=17, dynamo=False, do_constant_folding=True)
    del module
    gc.collect()
    import onnxruntime as ort
    cfg = ort.SessionOptions()
    cfg.intra_op_num_threads = 3
    cfg.inter_op_num_threads = 1
    cfg.enable_mem_pattern = False
    cfg.add_session_config_entry("session.intra_op.allow_spinning","0")
    engine = ort.InferenceSession(str(output), cfg, providers=["CPUExecutionProvider"])
    errors = []
    for n, (values, ref) in zip(sizes, oracle):
        value = engine.run(None, dict(zip(names,values)))[0]
        shape = (1,385,n) if part=="duration" else (1,1,512*n)
        relative = float(np.linalg.norm(value-ref)/max(np.linalg.norm(ref),1.e-7))
        if value.shape!=shape or not np.isfinite(relative) or relative>.0025:
            raise ValueError("Graph does not match the reference "+str((relative,value.shape,shape)))
        errors.append(dict(length=n, relative=relative))
        print(part, n, relative, flush=True)
    output.with_suffix(".json").write_text(json.dumps(dict(checkpoint=digest,sha256=checksum(output),
                                           errors=errors),indent=2),encoding="utf8")
    print("Verified", output.name, output.stat().st_size, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("checkpoint", type=Path)
    p.add_argument("--source", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--part", required=True, choices=["duration","decoder"])
    args = p.parse_args()
    if not args.name.isidentifier() or not args.name.isascii():
        p.error("Local export identifier required")
    torch.set_grad_enabled(False)
    torch.set_num_threads(3)
    torch.set_num_interop_threads(1)
    export_module(args.checkpoint, args.source, WORK/(args.name+"."+args.part+".onnx"), args.part)
