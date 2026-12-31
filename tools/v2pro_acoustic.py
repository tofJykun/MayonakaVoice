"""Convert a v2Pro acoustic checkpoint to a self-contained, reference-conditioned ONNX graph.

Developer-only. Upstream definitions are verified by v2pro_source. No package
contents are added to sys.path. User reference features never enter the release.
"""
from __future__ import annotations
import argparse
import ctypes
import os
from pathlib import Path
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot.runtime import require_memory,available_commit_mib
from tools.v2pro_source import prepare, WORK
from tools.v2pro_weights import load,sha
from tools.get_v2pro import HOME,check

os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="3"
os.environ["MKL_NUM_THREADS"]="3"
if os.name=="nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1),0x4000)
warnings.filterwarnings("ignore",category=FutureWarning)
require_memory(800)
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
import onnxruntime as ort

torch.set_num_threads(3)
torch.set_num_interop_threads(1)
torch.set_grad_enabled(False)
prepare()
from module.models_onnx import TextEncoder,ResidualCouplingBlock,Generator
from module.modules import MelStyleEncoder


def session(path):
    so=ort.SessionOptions()
    so.intra_op_num_threads=3
    so.inter_op_num_threads=1
    so.enable_cpu_mem_arena=False
    so.enable_mem_pattern=False
    so.add_session_config_entry("session.intra_op.allow_spinning","0")
    return ort.InferenceSession(str(path),so,providers=["CPUExecutionProvider"])


def features(folder, refs):
    from torchaudio.compliance.kaldi import fbank
    # These encoders are only used to prepare a fixed speaker reference.
    # The application doesn't ship either model or the recordings.
    signals={}
    for name in refs:
        with np.load(folder/(name+".npz"),allow_pickle=False) as data:
            x=torch.from_numpy(data["audio"].astype("f")).reshape(1,-1)
            if not 3*32000<=x.numel()<=10*32000 or not torch.isfinite(x).all() or x.abs().max()>1.01:
                raise ValueError("Expected normalized mono speech at 32 kHz, duration 3–10 seconds")
            signals[name]=x
    from torchaudio.functional import resample
    sixteen={k:resample(x,32000,16000,lowpass_filter_width=32) for k,x in signals.items()}
    obs={k:{} for k in signals}
    for file in ("sv.onnx","ssl.onnx"):
        require_memory(780)
        engine=session(check(HOME/file,file))
        for name,x in sixteen.items():
            if file=="sv.onnx":
                bank=fbank(x,num_mel_bins=80,sample_frequency=16000,dither=0)
                value=engine.run(None,{"audio_feature":bank.numpy()})[0]
                assert value.shape==(1,20480)
                obs[name]["sv"]=value
            else:
                value=engine.run(None,{"ref_audio_16k":F.pad(x,(0,9600)).numpy()})[0]
                assert value.ndim==3 and value.shape[1]==768
                obs[name]["ssl"]=value
            if not np.isfinite(value).all():
                raise ValueError("Nonfinite reference")
            print(name,file,value.shape,"commit",available_commit_mib(),flush=True)
        del engine
    for name,x in signals.items():
        spec=torch.stft(F.pad(x,(704,704),mode="reflect"),2048,hop_length=640,win_length=2048,
                        window=torch.hann_window(2048),center=False,return_complex=True)
        obs[name]["spec"]=torch.sqrt(spec.abs().square()+1.e-6)[:,:704].numpy()
        np.savez(folder/(name+".features.npz"),**obs[name])


class Acoustic(nn.Module):
    def __init__(self, weights, refs):
        super().__init__()
        self.enc_p=TextEncoder(192,192,768,2,6,3,0.,version="v2Pro")
        # The upstream ONNX wrapper also declares three unused projections
        # for a different encoder path. The native v2Pro encoder has none.
        for block in (self.enc_p.encoder_text,self.enc_p.encoder_ssl,self.enc_p.encoder2):
            if block.cond_layer_idx!=block.n_layers:
                raise ValueError("Unexpected speaker projection in this encoder")
            del block.spk_emb_linear
        self.dec=Generator(192,"1",[3,7,11],[[1,3,5]]*3,[10,8,2,2,2],512,[16,16,8,2,2],gin_channels=1024)
        self.flow=ResidualCouplingBlock(192,192,5,1,4,gin_channels=1024)
        self.ref_enc=MelStyleEncoder(704,style_vector_dim=1024)
        self.sv_emb=nn.Linear(20480,1024)
        self.ge_to512=nn.Linear(1024,512)
        self.prelu=nn.PReLU(num_parameters=1024)
        self.ssl_proj=nn.Conv1d(768,768,2,stride=2)
        self.eval()
        state={k:w for k,w in weights.items() if not k.startswith("quantizer.")}
        self.load_state_dict(state,strict=True)
        for mod in self.modules():
            if hasattr(mod,"weight_g"):
                torch.nn.utils.remove_weight_norm(mod)
        table=weights["quantizer.vq.layers.0._codebook.embed"].float()
        if table.shape!=(1024,768):
            raise ValueError("Unexpected acoustic codebook")
        self.register_buffer("table",table)
        conditioning=[]
        for ref in refs:
            spec,sv=ref["spec"],ref["sv"]
            style=self.ref_enc(spec,torch.ones_like(spec[:,:1]))
            conditioning.append(self.prelu(style+self.sv_emb(sv)[:,:,None]))
        ge=torch.stack(conditioning).mean(dim=0)
        self.register_buffer("ge",ge)
        self.register_buffer("g512",self.ge_to512(ge.transpose(1,2)).transpose(1,2))
        del self.sv_emb,self.prelu,self.ge_to512,self.ref_enc

    def codes(self,ssl):
        content=self.ssl_proj(ssl).transpose(1,2)
        dot=2.*(content@self.table.T)-self.table.square().sum(dim=1)
        return dot.argmax(dim=2)

    def forward(self,semantic,phones,noise):
        quantized=F.embedding(semantic,self.table).transpose(1,2).repeat_interleave(2,dim=2)
        _,m,logs,mask=self.enc_p(quantized,phones,self.g512)
        z=self.flow(m+noise*logs.exp(),mask,g=self.ge,reverse=True)
        return self.dec(z*mask,g=self.ge).reshape(-1)


def refdata(folder,name):
    with np.load(folder/(name+".features.npz"),allow_pickle=False) as data:
        return {k:torch.from_numpy(data[k].astype("f")) for k in ("spec","sv","ssl")}


def model(path,refs):
    require_memory(820)
    doc=load(path)
    cfg=doc["config"]["model"]
    if cfg.get("version")!="v2Pro" or cfg.get("gin_channels")!=1024 or cfg.get("semantic_frame_rate")!="25hz":
        raise ValueError("Only v2Pro 25 Hz, width 1024 is supported")
    return Acoustic(doc["weight"],refs)


def export(net,path):
    require_memory(1040)
    torch.manual_seed(73)
    def inputs(length):
        return (torch.randint(0,1024,(1,length)),torch.randint(0,311,(1,max(3,length//3))),
                torch.randn(1,192,2*length)*.5)
    example=inputs(42)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",category=UserWarning)
        warnings.filterwarnings("ignore",category=torch.jit.TracerWarning)
        torch.onnx.export(net,example,str(path),opset_version=17,input_names=["semantic","phones","noise"],
                            output_names=["waveform"],dynamo=False,do_constant_folding=True,
                            dynamic_axes={"semantic":{1:"frames"},"phones":{1:"phones_length"},
                                          "noise":{2:"twice_frames"},"waveform":{0:"samples"}})
    require_memory(460)
    check_onnx=session(path)
    for n in (9,31,57):
        data=inputs(n)
        target=net(*data).numpy()
        actual=check_onnx.run(None,dict(zip(("semantic","phones","noise"),[x.numpy() for x in data])))[0]
        if not np.isfinite(actual).all() or actual.size!=1280*n:
            raise ValueError("Incorrect acoustic timing")
        error=float(np.linalg.norm(actual-target)/max(1.e-4,np.linalg.norm(target)))
        if error>.004:
            raise ValueError(f"Inconsistent ONNX graph: {error}")
        print("Checked",n,"frames, normalized waveform error",round(error,7),flush=True)
    print("Acoustic ONNX",path.stat().st_size,sha(path),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--refs",nargs="+",required=True)
    p.add_argument("--features",action="store_true")
    p.add_argument("--checkpoint")
    p.add_argument("--export",action="store_true")
    args=p.parse_args()
    folder=args.folder.resolve()
    if not folder.is_relative_to(WORK.resolve()):
        p.error("Use a private subdirectory of .work/s2")
    if any(not x.isidentifier() for x in [*args.refs,args.checkpoint or "features"]):
        p.error("Only local identifiers are supported")
    if args.features:
        features(folder,args.refs)
    if args.checkpoint:
        refs=[refdata(folder,x) for x in args.refs]
        net=model(folder/(args.checkpoint+".pth"),refs)
        for ref,k in zip(refs,args.refs):
            codes=net.codes(ref["ssl"]).numpy()[0]
            np.save(folder/f"{args.checkpoint}_{k}.tokens.npy",codes,allow_pickle=False)
            print("Prompt",k,len(codes),"codes, distinct",len(set(codes.tolist())),flush=True)
        if args.export:
            export(net,folder/(args.checkpoint+"_"+"_".join(args.refs)+".acoustic.onnx"))
