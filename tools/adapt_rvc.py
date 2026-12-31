"""Private, low-commit adaptation of RVC v2 32k F0. Only pinned source and weights are read.

Use with requirements-export.txt, outside the voice application. No sessions,
recordings, executable Python or optimizer state are embedded in the plugin.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import sys
import time
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot.runtime import available_commit_mib, available_physical_mib
BASE = ROOT / ".work/train"
PINS = {
    "f0G32k.pth": "2332611297b8d88c7436de8f17ef5f07a2119353e962cd93cda5806d59a1133d",
    "models.py": "48db984e94306ac0c9ebfb0c98a45f5f2eacbc26767bd78640e1c8a5358b8c1d",
    "32k.json": "875a20c60efade18cc14632a4c577ea5d1cace477290c5c82e6d334682319613",
}
SEED = 34017
SR = 32000
HOP = 320


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def guard(needed=0):
    if available_commit_mib() < 1840+needed or available_physical_mib() < (710 if needed else 400):
        raise MemoryError("Memory pressure. Resume from last completed checkpoint.")


def initialize(threads):
    global np, torch, export_voices
    if os.name == "nt":
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
    guard(1210)
    os.environ["OMP_NUM_THREADS"] = str(threads)
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = str(threads)
    os.environ["DNNL_PRIMITIVE_CACHE_CAPACITY"] = "64"
    warnings.filterwarnings("ignore", category=FutureWarning)
    for name, sha in PINS.items():
        if digest(BASE/name) != sha:
            raise ValueError(f"Wrong file: {name}")
    import numpy as np
    import torch
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    torch.manual_seed(SEED)
    from tools import export_voices
    if not all((export_voices.SRC/f"infer/lib/infer_pack/{name}.py").is_file()
               for name in export_voices.MODULES):
        raise ValueError("Prepare pinned RVC support sources first")
    export_voices.prepare()
    sys.path.insert(0, str(BASE))


def load_base():
    return torch.load(BASE/"f0G32k.pth", weights_only=True, map_location="cpu")["model"]


def generator():
    from models import SynthesizerTrnMs768NSFsid
    cfg = json.loads((BASE/"32k.json").read_bytes())
    net = SynthesizerTrnMs768NSFsid(513, 40, sr=SR, is_half=False, **cfg["model"])
    net.load_state_dict(load_base(), strict=True)
    net.eval()
    net.remove_weight_norm()
    net.requires_grad_(False)
    return net


def prior_cache(net, folder, rows):
    with torch.no_grad():
        for i, row in enumerate(rows):
            guard()
            name = row["pcm"]
            dest = folder/(name+".prior")
            if dest.exists():
                continue
            with np.load(folder/(name+".npz"), allow_pickle=False) as data:
                x = torch.from_numpy(data["phone"].astype("f"))[None]
                p = torch.from_numpy(data["pitch"].astype("i8"))[None]
                n = x.size(1)
                if not 200 <= n <= 2200:
                    raise ValueError("Unexpected length")
                m, logs, _ = net.enc_p(x, p, torch.LongTensor([n]))
                if not torch.isfinite(m).all() or not torch.isfinite(logs).all():
                    raise ValueError("Invalid prior")
                with dest.with_suffix(".tmp").open("wb") as f:
                    np.savez(f, mean=m[0].half().numpy(), scale=logs[0].exp().half().numpy(),
                             f0=data["f0"], wave=data["wave"])
                dest.with_suffix(".tmp").replace(dest)
            if i%25 == 0 or i+1 == len(rows):
                print("Cached", i+1, "of", len(rows), "free", available_commit_mib(), flush=True)


def batch(folder, picks, frames):
    parts = []
    for row, position in picks:
        with np.load(folder/(row["pcm"]+".prior"), allow_pickle=False) as a:
            f0 = a["f0"]
            sub = frames + 2*10
            if len(f0) < sub+4:
                raise ValueError("Clip too short")
            start = int(position*(len(f0)-sub))
            for attempt in range(6):
                if np.count_nonzero(f0[start+10:start+10+frames]) >= .3*frames:
                    break
                start = (start+frames) % (len(f0)-sub)
            span = slice(start, start+sub)
            target = a["wave"][(start+10)*HOP:(start+10+frames)*HOP]
            parts.append((a["mean"][:, span], a["scale"][:, span], f0[span], target.astype("f")/32767.))
    return tuple(torch.from_numpy(np.stack(p).astype("f")) for p in zip(*parts))


def render(net, group, params, noise):
    mean, scale, f0, _ = group
    g = params["emb_g.weight"].unsqueeze(2).expand(mean.size(0), -1, -1)
    z = mean + torch.randn_like(mean)*scale*noise
    z = net.flow(z, torch.ones_like(z[:, :1]), g=g, reverse=True)
    return net.dec(z[:, :, 10:-10], f0[:, 10:-10], g=g)[:, 0]


def mel_basis(size, count):
    # Monotonic triangular mel filters, normalized to equal area.
    edges = 700*np.expm1(np.linspace(0, math.log1p(13500/700), count+2))
    freq = np.fft.rfftfreq(size, 1./SR)
    l, mid, r = [e[:, None] for e in (edges[:-2], edges[1:-1], edges[2:])]
    filt = np.maximum(0., np.minimum((freq-l)/(mid-l), (r-freq)/(r-mid)))
    return torch.from_numpy((filt/np.maximum(filt.sum(axis=1, keepdims=True), 1.e-8)).astype("f"))


def objective(pred, target, banks, speaker=None):
    # Match envelope, spectral shape and short-term energy, ignoring absolute
    # phase and differences in gain between independently recorded interviews.
    x = torch.cat((pred, target), dim=0)[:, 640:-640]
    x = .1*x / torch.sqrt(x.square().mean(dim=1, keepdim=True)+1.e-6)
    loss = 0.
    for n, window, mel in banks:
        frames = torch.stft(x, n, hop_length=n//4, window=window, return_complex=True)
        amp = (frames.abs().square()+1.e-8).sqrt()
        m = (mel @ amp).clamp_min(2.e-4).log()
        a, b = m.chunk(2)
        frame = (a-b).abs().mean()
        shape = (a.mean(dim=2)-b.mean(dim=2)).abs().mean()
        loud = (a.logsumexp(dim=1)-b.logsumexp(dim=1)).abs().mean()
        loss = loss + .5*frame + .38*shape + .12*loud
    loss = loss / len(banks)
    if speaker is not None:
        encoder, center = speaker
        with torch.no_grad():
            desired = torch.nn.functional.normalize(center + encoder(target), dim=1)
        similarity = (encoder(pred) * desired).sum(1).mean()
        loss = loss + 1.15 * (1. - similarity)
    return loss


def tuning_parameters(net, extended, tone):
    params = {"emb_g.weight": torch.nn.Parameter(net.emb_g.weight.mean(0, keepdim=True).clone())}
    if extended:
        for k, p in net.named_parameters():
            if k == "dec.cond.bias" or k.startswith("flow.") and k.endswith(".cond_layer.bias"):
                params[k] = p.requires_grad_(True)
        if len(params) != 6:
            raise ValueError("Unexpected speaker conditioning layout")
    if tone:
        for k, p in net.named_parameters():
            if k in ("dec.conv_pre.weight", "dec.conv_pre.bias", "dec.conv_post.weight") or (
                k.startswith("flow.") and k.endswith((".post.weight", ".post.bias"))
            ):
                params[k] = p.requires_grad_(True)
        if len(params) != 17:
            raise ValueError("Unexpected decoder or flow projection layout")
    return params


def save_checkpoint(path, state):
    tmp = path.with_suffix(".tmp")
    torch.save(state, tmp)
    tmp.replace(path)


def validate(net, folder, probes, frames, params, banks, speaker):
    scores = []
    with torch.no_grad(), torch.random.fork_rng(devices=[]):
        torch.manual_seed(SEED+1)
        for entry in probes:
            g = batch(folder, [entry], frames)
            o = render(net, g, params, .66)
            scores.append(float(objective(o, g[-1], banks, speaker)))
    return sum(scores)/len(scores)


def tune(folder, rows, args):
    net = generator()
    prior_cache(net, folder, rows)
    if args.cache:
        return
    del net.enc_p, net.enc_q
    guard(160)
    train = [r for r in rows if r["split"] == "train"]
    dev = [r for r in rows if r["split"] == "dev"]
    dev.sort(key=lambda r: (r["source"], r["pcm"]))
    if not train or not dev:
        raise ValueError("Empty split")
    # Fixed validation crops span multiple recordings. No holdout is read.
    vr = random.Random(SEED+1)
    probes = [(dev[int(i*len(dev)/args.probes)], vr.random()) for i in range(args.probes)]
    banks = [(n, torch.hann_window(n), mel_basis(n, count)) for n, count in ((1024, 80), (512, 48))]
    params = tuning_parameters(net, not args.vector_only, args.tone)
    speaker = None
    if args.tone:
        from tools.tone_loss import ToneLoss, training_centroid
        from dot.paths import TTS_HOME
        encoder = ToneLoss(TTS_HOME/"openvoice/tone_color_extract_model.onnx")
        speaker = encoder, training_centroid(folder, rows, encoder)
    if args.init:
        parent = folder/args.init/"best.pt"
        donor = torch.load(parent, weights_only=True, map_location="cpu")
        if donor["meta"]["data"] != digest(folder/"input.json") or donor["meta"]["generator"] != PINS["f0G32k.pth"]:
            raise ValueError("Base checkpoint belongs to a different corpus or generator")
        with torch.no_grad():
            for k, p in donor["params"].items():
                params[k].copy_(p)
        del donor
    initial = {k:v.detach().clone() for k,v in params.items()}
    m = {k:torch.zeros_like(v) for k,v in params.items()}
    v = {k:torch.zeros_like(t) for k,t in params.items()}
    meta = dict(data=digest(folder/"input.json"), generator=PINS["f0G32k.pth"], frames=args.frames,
                probes=args.probes, vector_only=args.vector_only, seed=SEED, learning_rate=args.rate,
                batch=args.batch, count=sum(p.numel() for p in params.values()))
    if args.init:
        meta.update(parent=digest(parent))
    if args.tone:
        from tools.tone_loss import ENCODER
        meta.update(encoder=ENCODER, tone_weight=1.15, version=2)
    run = folder / args.run
    run.mkdir(exist_ok=True)
    state, best = run/"latest.pt", run/"best.pt"
    history = []
    start, record = 0, 1.e10
    if state.exists():
        checkpoint = torch.load(state, weights_only=True, map_location="cpu")
        if checkpoint["meta"] != meta:
            raise ValueError("Use a different run name for a new experiment")
        with torch.no_grad():
            for k in params:
                params[k].copy_(checkpoint["params"][k])
        start = checkpoint["step"]
        record, m, v, history = (checkpoint[k] for k in ("record", "m", "v", "history"))
    print("Adaptation", meta, "resume", start, "commit", available_commit_mib(), flush=True)
    start_time = time.monotonic()
    losses = []
    # A deterministic clip permutation per epoch makes resumption independent
    # of Python, torchaudio and system RNG state.
    def sample(idx):
        epoch, offset = divmod(idx, len(train))
        rng = random.Random(SEED+epoch)
        order = list(range(len(train)))
        rng.shuffle(order)
        return train[order[offset]], random.Random(idx+7*SEED).random()
    for step in range(start, args.steps+1):
        if step == start and history:
            continue
        guard()
        if step:
            group = batch(folder, [sample((step-1)*args.batch+i) for i in range(args.batch)], args.frames)
            torch.manual_seed(SEED+step)
            pred = render(net, group, params, .55 if step%4 else .66)
            loss = objective(pred, group[-1], banks, speaker)
            penalty = sum((params[k]-initial[k]).square().mean()*(.002 if k=="emb_g.weight" else .05)
                          for k in params)
            train_loss = loss + penalty
            if not torch.isfinite(train_loss):
                raise ValueError("Non-finite loss")
            train_loss.backward()
            losses.append(float(loss.detach()))
            lr = args.rate / math.sqrt(1.+step/400)
            with torch.no_grad():
                for k, weight in params.items():
                    grad = weight.grad
                    if grad is None or not torch.isfinite(grad).all():
                        raise ValueError("Invalid gradient: "+k)
                    m[k].mul_(.9).add_(grad, alpha=.1)
                    v[k].mul_(.995).addcmul_(grad, grad, value=.005)
                    size = lr * (1. if k=="emb_g.weight" else .25)
                    if ".post." in k or k.startswith(("dec.conv_pre.", "dec.conv_post.")):
                        size = lr * .0075
                    size *= math.sqrt(1.-.995**step)/(1.-.9**step)
                    weight.addcdiv_(m[k], v[k].sqrt().add_(1.e-7), value=-size)
                    weight.grad = None
            del pred, train_loss, penalty, loss, group
        if step < 3 or step%20 == 0:
            print("Step", step, "seconds", round(time.monotonic()-start_time, 1),
                  "memory", available_commit_mib(), available_physical_mib(), flush=True)
        if step%args.interval == 0 or step==args.steps:
            score = validate(net, folder, probes, args.frames, params, banks, speaker)
            snapshot = dict(step=step, dev=round(score, 6),
                            train=round(sum(losses)/len(losses), 6) if losses else None)
            history.append(snapshot)
            losses.clear()
            print("Validation", snapshot, flush=True)
            if score < record:
                record = score
                save_checkpoint(best, dict(meta=meta, params=params, step=step, score=score))
            (run/"metrics.json").write_text(json.dumps(dict(meta=meta, history=history), indent=2)+"\n", encoding="utf8")
        if step%20 == 0 or step%args.interval == 0 or step==args.steps:
            save_checkpoint(state, dict(meta=meta, params=params, step=step, record=record, history=history, m=m, v=v))


def export(folder, args):
    run = folder / args.run
    chk = torch.load(run/"best.pt", weights_only=True, map_location="cpu")
    if chk["step"] == 0 or chk["meta"]["data"] != digest(folder/"input.json"):
        raise ValueError("Training did not improve validation or the input manifest changed")
    data = {k:v for k,v in load_base().items() if not k.startswith("enc_q.")}
    for k, v in chk["params"].items():
        if k not in data or (k != "emb_g.weight" and data[k].shape != v.shape):
            raise ValueError("Wrong checkpoint")
        data[k] = v.detach().clone()
    cfg = [513, 40, 192, 192, 768, 2, 6, 3, 0, "1", [3,7,11], [[1,3,5]]*3,
           [10,8,2,2], 512, [20,16,4,4], 1, 256, SR]
    dest = run/(args.corpus+".pth")
    save_checkpoint(dest, dict(config=cfg, weight=data, f0=1, version="v2"))
    del data
    guard(480)
    warnings.filterwarnings("ignore", category=torch.jit.TracerWarning)
    export_voices.export(dest, run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus")
    parser.add_argument("--run", default="adapt")
    parser.add_argument("--threads", type=int, choices=(1,2,3,4), default=3)
    parser.add_argument("--frames", type=int, choices=range(30, 121), default=52)
    parser.add_argument("--batch", type=int, choices=(1,2,3), default=1)
    parser.add_argument("--probes", type=int, choices=range(3, 49), default=12)
    parser.add_argument("--interval", type=int, default=100)
    parser.add_argument("--rate", type=float, default=.035)
    parser.add_argument("--steps", type=int, default=800)
    parser.add_argument("--vector-only", action="store_true")
    parser.add_argument("--init", help="Prior validated run on exactly this corpus")
    parser.add_argument("--tone", action="store_true", help="Fit speaker features and projection layers")
    parser.add_argument("--cache", action="store_true")
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    if args.tone and args.vector_only or args.init == args.run:
        parser.error("Incompatible adaptation options")
    if not all(re.fullmatch(r"[a-z0-9_-]{1,40}", x) for x in (args.corpus, args.run, args.init or "none")):
        raise ValueError("Invalid directory name")
    folder = BASE/args.corpus
    rows = json.loads((folder/"input.json").read_bytes())["rows"]
    if not all(r["split"] in ("train", "dev") and re.fullmatch(r"[0-9a-f]{64}", r["pcm"]) for r in rows):
        raise ValueError("Unexpected data in fitting set")
    initialize(args.threads)
    if args.export:
        export(folder, args)
    else:
        tune(folder, rows, args)


if __name__ == "__main__":
    main()
