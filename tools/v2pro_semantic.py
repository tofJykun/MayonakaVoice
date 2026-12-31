"""Export a v2Pro semantic decoder for prefill and cached single-token inference.

This implements the public 24-layer, post-norm GPT-SoVITS architecture. Parameters
come exclusively from the selected, restricted-load checkpoint. The vocabulary
has 732 phone IDs and 1025 semantic entries. No remote programs are imported.
"""
from __future__ import annotations
import argparse
import json
import ctypes
from pathlib import Path
import sys
import os
import math

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="3"
if os.name=="nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1),0x4000)
from dot.runtime import require_memory
from tools.v2pro_weights import load,sha

import numpy as np
import onnx
from onnx import helper as h, numpy_helper as nh, TensorProto as T

DIM=512
LAYERS=24
SLOTS=1024


def positions():
    terms=np.outer(np.arange(SLOTS,dtype=np.float32),np.exp(
        -np.arange(0,DIM,2,dtype=np.float32)*math.log(10000.)/DIM))
    return np.stack([np.sin(terms),np.cos(terms)],axis=2).reshape(SLOTS,DIM)


def graph(weights,quantize=True):
    params,nodes,scalars=[],[],{}
    def p(k):
        return weights["model."+k].float().numpy()
    def constant(key,val):
        val=np.asarray(val)
        if val.dtype.kind=="f" and not np.all(np.isfinite(val)):
            raise ValueError("Nonfinite decoder weights")
        params.append(nh.from_array(val,name=key))
        return key
    def scalar(val):
        if val not in scalars:
            scalars[val]=constant("idx_"+str(val),np.int64(val))
        return scalars[val]
    def op(kind,*args,outputs=1,out=None,**attr):
        tag=f"t{len(nodes)}"
        result=[out or tag] if outputs==1 else [tag+"_"+str(i) for i in range(outputs)]
        nodes.append(h.make_node(kind,list(args),result,name=tag+"_"+kind,**attr))
        return result[0] if outputs==1 else result
    def linear(x,key,*,packed=False,bias=True,integer=None):
        sep="_" if packed else "."
        w=p(key+sep+"weight")
        if quantize if integer is None else integer:
            # Per-output channel signed weights. Dynamic activation quantization
            # leaves the inputs, normalization, attention and caches in float32.
            scale=np.maximum(np.max(np.abs(w),axis=1)/127.,1.e-9)
            q=np.rint(w/scale[:,None]).clip(-127,127).astype(np.int8)
            qx,xscale,z=op("DynamicQuantizeLinear",x,outputs=3)
            prod=op("MatMulInteger",qx,constant(key+".q",q.T.copy()),z)
            y=op("Mul",op("Cast",prod,to=T.FLOAT),op("Mul",xscale,constant(key+".scale",scale)))
        else:
            y=op("MatMul",x,constant(key+".W",w.T.copy()))
        if bias:
            y=op("Add",y,constant(key+".b",p(key+sep+"bias")))
        return y
    def norm(x,k):
        return op("LayerNormalization",x,constant(k+".gamma",p(k+".weight")),
                  constant(k+".beta",p(k+".bias")),axis=-1,epsilon=1.e-5)
    table=np.concatenate([p("ar_text_embedding.word_embeddings.weight")+p("bert_proj.bias"),
                          p("ar_audio_embedding.word_embeddings.weight")])
    if table.shape!=(1757,DIM) or len(weights)!=295:
        raise ValueError("Unexpected GPT-SoVITS S1 architecture")
    pe=positions()
    absolute=np.concatenate([p("ar_text_position.alpha")*pe,p("ar_audio_position.alpha")*pe])
    x=op("Add",op("Gather",constant("embeddings",table),"tokens",axis=0),
         op("Gather",constant("sinusoids",absolute),"positions",axis=0))
    # Context rows are zero for non-Mandarin inputs, absent BERT and semantic tokens.
    x=op("Add",x,linear("context","bert_proj",bias=False,integer=False))
    shape=constant("heads",np.array([-1,16,32],dtype=np.int64))
    merged=constant("merged",np.array([-1,512],dtype=np.int64))
    scale=constant("attention_scale",np.float32(1./math.sqrt(32.)))
    new_axis=constant("axis0",np.array([0],dtype=np.int64))
    # Keep one preallocated history matrix in the host. The width of the
    # causal mask tells the graph which rows are valid for this call.
    used=op("Sub",op("Shape","mask",start=1),op("Shape","tokens"))
    def past(index):
        rows=op("Gather","past",scalar(index),axis=0)
        return op("Slice",rows,new_axis,used,new_axis)
    cache=[]
    for layer in range(LAYERS):
        prefix=f"h.layers.{layer}."
        qkv=linear(x,prefix+"self_attn.in_proj",packed=True)
        q,k,v=op("Split",qkv,axis=1,outputs=3)
        cache.extend(op("Unsqueeze",u,new_axis) for u in (k,v))
        k=op("Concat",past(2*layer),k,axis=0)
        v=op("Concat",past(2*layer+1),v,axis=0)
        q=op("Transpose",op("Reshape",q,shape),perm=[1,0,2])
        k=op("Transpose",op("Reshape",k,shape),perm=[1,2,0])
        v=op("Transpose",op("Reshape",v,shape),perm=[1,0,2])
        scores=op("Add",op("Mul",op("MatMul",q,k),scale),"mask")
        a=op("MatMul",op("Softmax",scores,axis=-1),v)
        a=op("Reshape",op("Transpose",a,perm=[1,0,2]),merged)
        x=norm(op("Add",x,linear(a,prefix+"self_attn.out_proj")),prefix+"norm1")
        t=linear(op("Relu",linear(x,prefix+"linear1")),prefix+"linear2")
        x=norm(op("Add",x,t),prefix+"norm2")
    y=linear(op("Gather",x,scalar(-1),axis=0),"ar_predict_layer",bias=False,integer=False)
    op("Identity",y,out="logits")
    op("Concat",*cache,out="present",axis=0)
    vi=h.make_tensor_value_info
    inputs=[vi("tokens",T.INT64,["n"]),vi("positions",T.INT64,["n"]),
            vi("context",T.FLOAT,["n",1024]),vi("past",T.FLOAT,[48,"cached",512]),
            vi("mask",T.FLOAT,["n","total"])]
    outputs=[vi("logits",T.FLOAT,[1025]),vi("present",T.FLOAT,[48,"n",512])]
    model=h.make_model(h.make_graph(nodes,"MayonakaVoice_semantic",inputs,outputs,params),
                       producer_name="MayonakaVoice",opset_imports=[h.make_opsetid("",17)])
    model.ir_version=9
    return model


def reference(weights,inputs):
    # Independent implementation with Torch's reference scaled attention and linear layers.
    import torch
    from torch.nn import functional as F
    def p(k):
        return weights["model."+k].float()
    def layer(x,k):
        return F.linear(x,p(k+".weight"),p(k+".bias"))
    def norm(x,k):
        return F.layer_norm(x,[DIM],p(k+".weight"),p(k+".bias"),1.e-5)
    tokens,pos,context,past,mask=[torch.from_numpy(inputs[k]) for k in ("tokens","positions","context","past","mask")]
    pe=torch.from_numpy(positions())
    emb=torch.cat([p("ar_text_embedding.word_embeddings.weight")+p("bert_proj.bias"),
                   p("ar_audio_embedding.word_embeddings.weight")])
    x=emb[tokens]+torch.cat([pe*p("ar_text_position.alpha"),pe*p("ar_audio_position.alpha")])[pos]
    x+=F.linear(context,p("bert_proj.weight"))
    cache=[]
    heads=lambda t:t.reshape(-1,16,32).transpose(0,1)
    for i in range(LAYERS):
        prefix=f"h.layers.{i}."
        q,k,v=F.linear(x,p(prefix+"self_attn.in_proj_weight"),p(prefix+"self_attn.in_proj_bias")).chunk(3,dim=-1)
        cache.extend((k,v))
        kk,vv=torch.cat([past[2*i],k]),torch.cat([past[2*i+1],v])
        attn=F.scaled_dot_product_attention(heads(q),heads(kk),heads(vv),attn_mask=mask)
        x=norm(x+layer(attn.transpose(0,1).reshape(-1,512),prefix+"self_attn.out_proj"),prefix+"norm1")
        x=norm(x+layer(F.relu(layer(x,prefix+"linear1")),prefix+"linear2"),prefix+"norm2")
    return F.linear(x[-1],p("ar_predict_layer.weight")).numpy(),torch.stack(cache).numpy()


def validate(checkpoint,path,quantize):
    import onnxruntime as ort
    import torch
    cfg=ort.SessionOptions()
    cfg.intra_op_num_threads=3
    cfg.inter_op_num_threads=1
    cfg.add_session_config_entry("session.intra_op.allow_spinning","0")
    engine=ort.InferenceSession(str(path),cfg,providers=["CPUExecutionProvider"])
    weights=load(checkpoint)["weight"]
    rng=np.random.default_rng(133)
    cache=np.zeros((48,1,512),"f")
    for n in (32,1,1,1):
        t=n//2
        data=dict(tokens=np.r_[rng.integers(0,732,t),rng.integers(732,1756,n-t)].astype(np.int64),
                  positions=np.r_[np.arange(t),np.arange(1024,1024+n-t)].astype(np.int64),
                  context=np.zeros((n,1024),np.float32),past=cache,
                  mask=np.zeros((n,n+cache.shape[1]),np.float32))
        data["mask"][:,0]=-10000
        if t:
            data["mask"][:t,-(n-t):]=-10000
            data["mask"][t:,-(n-t):]=np.triu(np.full((n-t,n-t),-10000,dtype="f"),1)
        trial=dict(data,past=np.pad(cache,((0,0),(0,37),(0,0)),constant_values=1.75))
        logits,new=engine.run(None,trial)
        expected,kv=reference(weights,data)
        for key,a,b in (("logits",logits,expected),("cache",new,kv)):
            shape=(1025,) if key=="logits" else (48,n,512)
            if a.shape!=shape or not np.isfinite(a).all():
                raise ValueError("Invalid decoder output")
            similarity=float(np.sum(a*b)/(np.linalg.norm(a)*np.linalg.norm(b)))
            print(n,key,"cosine",round(similarity,7),flush=True)
            if similarity<(.95 if quantize else .99999):
                raise ValueError("Decoder failed parity comparison")
        cache=np.concatenate((cache,new),axis=1)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("checkpoint",type=Path)
    p.add_argument("--float",action="store_true")
    p.add_argument("--check-only",action="store_true")
    args=p.parse_args()
    require_memory(1536)
    import torch
    torch.set_num_threads(3)
    torch.set_num_interop_threads(1)
    torch.set_grad_enabled(False)
    dest=args.checkpoint.with_suffix(".fp32.onnx" if args.float else ".semantic.onnx")
    if not args.check_only:
        state=load(args.checkpoint)
        model=graph(state["weight"],not args.float)
        del state
        onnx.save(model,dest)
        del model
        onnx.checker.check_model(str(dest))
    validate(args.checkpoint,dest,not args.float)
    digest=sha(dest)
    dest.with_suffix(".json").write_text(json.dumps(dict(cache_layout="bounded",sha256=digest,
                                        checkpoint=sha(args.checkpoint)))+"\n",encoding="utf8")
    print("Verified",dest.name,dest.stat().st_size,digest)
