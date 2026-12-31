"""Install optional, key-free service descriptors. This script never contacts a provider."""
import argparse
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot import services,voicepack
from dot.paths import TTS_HOME


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install",action="store_true")
    args=parser.parse_args()
    home=TTS_HOME if args.install else ROOT/".work/service-demo"
    copies=0
    for i,(key,spec) in enumerate(services.CATALOG.items(),start=400):
        dest=voicepack.folder(home)/("online_"+key.replace(":","_")+".voma")
        header=spec.metadata(key,i)
        if dest.exists():
            if voicepack.read(dest).meta!={"version":1,**header}:
                raise FileExistsError(dest.name)
        else:
            voicepack.write(dest,header)
            copies+=1
    print(copies,"installed,",len(services.CATALOG),"cloud voice descriptors verified")
    local=voicepack.list_voices(home)
    total=voicepack.list_voices(home,services=True)
    if set(total)-set(local)!=set(services.CATALOG):
        raise ValueError("Check cloud voice inventory.")
    print(len(local),"local voices.",len(voicepack.scan(home)[1]),"rejected files")


if __name__=="__main__":
    main()
