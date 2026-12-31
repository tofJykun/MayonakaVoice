"""Build the export-time Mandarin phone-ID table from a pinned version."""
from tools.v2pro_source import CLEAN, prepare


def table():
    prepare()
    from text.symbols2 import symbols
    if len(symbols)!=732:
        raise ValueError("Wrong phoneme set")
    ids={v:i for i,v in enumerate(symbols)}
    result={k:ids[k] for k in ",.!?"}
    for line in (CLEAN/"text/opencpop-strict.txt").read_text(encoding="utf8").splitlines():
        if line.strip():
            name,initial,final=line.split()
            result[name]=[ids[initial]]+[ids[final+str(t)] for t in range(1,6)]
    return result
