"""Convert verified local RVC sources into stand-alone .voma files."""
from pathlib import Path
import json
import sys
import warnings
import torch
import export_voices as rv
from pack_voices import SINGERS, package, vp, TTS_HOME

BASE = TTS_HOME / "rvc/sources/collection"


def run(names):
    rv.prepare()
    torch.set_num_threads(4)
    warnings.filterwarnings("ignore", category=torch.jit.TracerWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    for name in names or SINGERS:
        source = SINGERS[name]
        path = BASE / (name + ".pth")
        receipt = json.loads(path.with_suffix(".json").read_bytes())
        if receipt["sha256"] != source["sha256"] or vp.checksum(path) != receipt["weight_sha256"]:
            raise ValueError("Unverified source " + name)
        key = "rvc:" + name
        if vp.get(TTS_HOME, key):
            vp.get(TTS_HOME, key).verify()
            print("Already exists", name, flush=True)
            continue
        graph = rv.export(path, BASE / "export")
        item = package(key, source["zh"]+"  ·  RVC", source["en"]+"  ·  RVC",
                       20 + list(SINGERS).index(name), model=graph)
        item.verify()
        if item.meta["sha256"] != vp.checksum(graph):
            raise RuntimeError("Packed data mismatch")
        print("Packaged", item.path.name, flush=True)
        graph.unlink()
        graph.with_suffix(".json").unlink()


if __name__ == "__main__":
    run(sys.argv[1:])
