"""VOMA Speech 1. Apply bounded focus to a validated word span.

The attention path uses 32 kHz v2Pro audio. Stock voices may reuse an idle
recognizer. Never retain text, intermediate scores or timing data after a render.
"""
from __future__ import annotations

import re
import numpy as np


def locate(weights, spoken, focus):
    """Align in-order characters to frames with stay / advance transitions."""
    if (not isinstance(weights, np.ndarray) or weights.dtype != np.float32
            or weights.ndim != 3 or weights.shape[0] != 1
            or not isinstance(spoken, str) or not re.fullmatch(r"[\u3400-\u9fff]{4,40}[.!?]?", spoken)
            or not isinstance(focus, tuple) or len(focus) != 2 or any(type(i) is not int for i in focus)):
        return None
    n = len(spoken.rstrip(".!?"))
    begin, end = focus
    _, frames, columns = weights.shape
    if (not 0 <= begin < end <= n or end-begin > 8 or end-begin == n
            or columns != 2*n + (len(spoken)-n) or not 3*n <= frames <= min(600,34*n)):
        return None
    if (not np.isfinite(weights).all() or weights.min() < -1e-6 or weights.max() > 1.00001
            or np.max(np.abs(weights.sum(2)-1)) > .002):
        return None
    # The supported front end encodes one initial and one final per Han character.
    probability = weights[0,:,:2*n:2] + weights[0,:,1:2*n:2]
    score = np.log(np.maximum(1e-7, probability))
    cost = np.full(n,-1e8,dtype=np.float32)
    cost[0] = score[0,0]
    previous = np.empty_like(cost)
    previous[0] = -1e8
    take = np.zeros((frames,n), dtype=bool)
    for i in range(1,frames):
        previous[1:] = cost[:-1]
        np.greater(previous,cost,out=take[i])
        np.maximum(cost,previous,out=cost)
        cost += score[i]
    path = np.empty(frames, dtype=np.int32)
    pos = n-1
    for i in range(frames-1,-1,-1):
        path[i] = pos
        pos -= int(take[i,pos])
    if pos:
        return None
    edges = np.r_[0, np.flatnonzero(np.diff(path))+1, frames]
    lengths = np.diff(edges)
    left, right = int(edges[begin]), int(edges[end])
    if right-left < 6 or min(lengths[begin:end]) < 3 or max(lengths[begin:end]) > 30:
        return None
    assigned = probability[np.arange(frames),path]
    loss = probability.max(1)-assigned
    if (assigned.mean() < .20 or loss.mean() > .23 or assigned[left:right].mean() < .27
            or loss[left:right].mean() > .15):
        return None
    for boundary in (begin,end):
        if boundary in (0,n):
            continue
        if min(lengths[boundary-1:boundary+1]) < 3:
            return None
        pivot = edges[boundary]
        before = probability[max(0,pivot-5):pivot]
        after = probability[pivot:pivot+5]
        a = float(np.mean(before[:,boundary-1]-before[:,boundary]))
        b = float(np.mean(after[:,boundary]-after[:,boundary-1]))
        if min(a,b) < .05 or a+b < .28:
            return None
    return left, right, assigned[left:right]


def emphasize(samples, weights, spoken, focus, factor):
    """Only alter the confident voiced core. Return the original array on abstention."""
    hop = 640
    region = locate(weights, spoken, focus)
    if (region is None or not isinstance(samples,np.ndarray) or samples.dtype != np.float32
            or samples.shape != (weights.shape[1]*hop,) or type(factor) is not int
            or not 1000 < factor <= 1120 or not np.isfinite(samples).all()):
        return samples
    left, right, assigned = region
    power = np.mean(samples.reshape(-1,hop)**2, axis=1)
    threshold = .0018 * float(np.percentile(power,90))
    if threshold < 1e-9:
        return samples
    quiet = power[left:right] < threshold
    transitions = np.diff(np.r_[0,quiet.astype(np.int8),0])
    if np.any(np.flatnonzero(transitions==-1) - np.flatnonzero(transitions==1) >= 7):
        return samples
    active = np.flatnonzero((power[left:right] > threshold) & (assigned > .16))
    if len(active) < 4:
        return samples
    start = (left + int(active[0]))*hop + 576
    stop = (left + int(active[-1])+1)*hop - 576
    if stop-start < .078*32000:
        return samples
    return fade_gain(samples, start, stop, 32000, factor)


def fade_gain(samples, start, stop, sample_rate, factor=1060):
    """Bounded cosine ramp over a previously validated voiced interval."""
    if not (0 <= start < stop <= len(samples) and stop-start >= .078*sample_rate
            and type(factor) is int and 1000 < factor <= 1120):
        return samples
    part = samples[start:stop]
    peak = float(np.max(np.abs(part)))
    if not .003 <= peak < 1:
        return samples
    gain = min(factor/1000., .965/peak)
    if gain < 1.012:
        return samples
    # 18 ms on each side stays untouched. Fade the gain in and out over at most 65 ms.
    ramp = min(round(.065*sample_rate), (len(part)-1)//2)
    envelope = (.5-.5*np.cos(np.linspace(0,np.pi,ramp,dtype=np.float32)))*(gain-1)
    out = samples.copy()
    out[start:stop] *= gain
    out[start:start+ramp] = part[:ramp]*(1+envelope)
    out[stop-ramp:stop] = part[-ramp:]*(1+envelope[::-1])
    return out


def timed_focus(samples, rate, text, span, tokens, times):
    """Conservative path for a stock reader without native frame indices.

    Only complete, exact transcriptions qualify. Repeated words are located
    by offset. Do not turn a missing or uncertain word into a phrase accent.
    """
    if (not isinstance(samples,np.ndarray) or samples.ndim!=1 or samples.dtype!=np.float32
            or type(rate) is not int or not 8000<=rate<=48000 or not .4<=len(samples)/rate<=6.
            or not isinstance(text,str) or not isinstance(span,tuple) or len(span)!=2
            or any(type(i) is not int for i in span) or len(tokens)!=len(times) or not 2<=len(times)<=80):
        return samples
    raw = text.strip().rstrip(".!?。！？").casefold()
    a,b = span
    if not (0<=a<b<=len(raw) and 0<b-a<=24 and b-a<len(raw)):
        return samples
    positions = {}
    heard = ""
    previous = -1.
    for token, t in zip(tokens, times):
        if not isinstance(token,str) or not token or not previous<t<len(samples)/rate or t<0:
            return samples
        token = token.casefold()
        positions[len(heard)+len(token)-len(token.lstrip())] = t
        heard += token
        previous = t
    if heard.rstrip(".!?。！？")!=raw or a not in positions:
        return samples
    while b<len(raw) and raw[b]==" ":
        b+=1
    if b not in positions and b!=len(raw):
        return samples
    left = positions[a]
    right = positions.get(b,len(samples)/rate)
    if not .16<=right-left<=1.05:
        return samples
    # Timestamps have a 60 ms grid. Stay away from adjacent words and
    # decline to boost a long silence between syllables.
    start = round((left+.035)*rate)
    end = round((right-.035)*rate)
    hop = rate//100
    segment = samples[start:end]
    levels = np.mean(segment[:len(segment)//hop*hop].reshape(-1,hop)**2,axis=1)
    quiet = levels < max(1e-8, .0018*float(np.percentile(levels,90)))
    changes = np.diff(np.r_[0,quiet.astype(np.int8),0])
    if np.any(np.flatnonzero(changes==-1)-np.flatnonzero(changes==1)>=14):
        return samples
    return fade_gain(samples,start,end,rate,1100)
