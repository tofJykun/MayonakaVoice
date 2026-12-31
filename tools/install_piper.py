"""Pinned INT8 Piper speakers from the sherpa-onnx release. Install only in the TTS directory."""
from __future__ import annotations

import concurrent.futures as cf
import json
from pathlib import Path
import sys
from install_models import PACKS, TTS, install

ROOT = TTS / "piper"
FILES = {
    "zh_CN-xiao_ya-medium": (14016124, "eab027e194e70289233cf12308373611fa4e2e96ef2d97354ef433ab663d831f"),
    "zh_CN-chaowen-medium": (14011298, "f5f7c8628427fbb259ea4b7ec1a9a822a0c04e3f267071f0abfa0610371d9e0c"),
    "en_US-amy-medium": (21028122, "bd23c0aa629eb3719448582f45ede49e8fa6a679061fed5eab16a6a6fd8e7e82"),
    "en_US-lessac-medium": (20969179, "f1c6d0295cf16087b05f80fdca5b44daca5cd78e2c425d419a42ba34929805f9"),
    "en_US-ryan-medium": (21083446, "376eb489d42e98cb49f0e13a633e8d88580bd247ed8aacc298a733210404f771"),
    "en_US-kristin-medium": (20882061, "16289d7ee8e6b2311a0a0af6531a55f498f82499644a1bb6fddb991fe6fa950c"),
    "en_US-joe-medium": (21230019, "644527f29eca0ada5595d7b6e4daf6388f5ac0c4870b4d42996a6687fcefeb37"),
    "en_US-ljspeech-medium": (21090429, "24dc3bd77dd48c291e52c297878d3437c9492f245d823d7f6a06c4bbb67f4b6b"),
    "en_GB-alan-medium": (21103831, "f0b2526c9600657141ccbbe412f6159dceedab5bab4ba4e8857d9443acb50de4"),
    "en_GB-jenny_dioco-medium": (20950036, "db7ed4edd3c1e28b1afdecd9a77f5cb44db326f687632ffd364be513ec6a11e6"),
    "en_GB-cori-medium": (20768736, "169ca8aff3adb271f009a4924c99928a811dbf2b52eaca2dbb460e8c34478c93"),
    "en_GB-alba-medium": (21104326, "f7581d123ae977f64f3032bb247d4deeac8440e881d918d36fdd36d8f1030fb7"),
    "de_DE-thorsten-medium": (20949833, "07e240b7b9c1fc9211d5a69512f8cbe11b3286c2ed79c15c076ac6ed427fdf13"),
    "de_DE-ramona-low": (21199380, "e532ddcbb09c16a65f56441bbbbf301083d2ea5b18ce937775303942f2b7a8f4"),
    "es_ES-davefx-medium": (21171632, "8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125"),
    "fr_FR-siwis-medium": (20914888, "3909cff9b3cfd4820c66aa13bf554315c82e34899c161f0b446ece372bc4b5ec"),
    "fr_FR-tom-medium": (21019617, "b158f884eb4231b8dddd372c3dc506949630c992a8e48ca692a90323e8bb4e09"),
    "it_IT-paola-medium": (21143212, "2b975ed305391c056944a4dde67ee754dd824099503a860295bb4c1d724662d8"),
    "it_IT-riccardo-x_low": (13329285, "afc2ea457fd45420dbdd87db4b3927b4fc97b00511964d474bb43e03092d37c1"),
    "pt_BR-faber-medium": (21336772, "dbc8b1d7d729fd417ea78a350ed35696c928770ac93513d3f507bd4e88eee3fd"),
    "ru_RU-irina-medium": (21149417, "b0000a509f7551a80742eed5c43b8eb03f469cb9f0a42f6feee96ce0da0ebab8"),
    "ru_RU-dmitri-medium": (21129441, "7636793307f634ce54c6e65528a91a61683114f1a6635a08caf64ba6c54e6a63"),
    "nl_NL-ronnie-medium": (21158108, "eb16022c9c8ee48b75dc833e8a8b04e08730929ea68cde9b67e2dc712f988978"),
    "pl_PL-gosia-medium": (21109262, "72acac4c4b031725c41a61b3af0314a3d30e1ec2cd83ee410ea5f9e6d2d9d4fb"),
    "tr_TR-fettah-medium": (21186168, "4374bfdabb88ada0f3edf9bd46eacf1c5391a8a93bdce364196495891e5bc323"),
    "hi_IN-priyamvada-medium": (21097319, "2997c7bbc211e524af83dfdffe7712942f10bd76c079a526af2e09d1f36a92f2"),
    "ar_JO-kareem-medium": (20968771, "215910431bbe8236b77242b19d869a4eda6073e9cd424bec45b6d4a59a790d82"),
}


def setup():
    for key, (size, checksum) in FILES.items():
        PACKS[key] = (ROOT, f"tts-models/vits-piper-{key}-int8.tar.bz2", size, checksum)


def share_data(keys):
    """Share identical dictionaries on NTFS. Keep each upstream path and checksum valid."""
    seen = {}
    saved = 0
    for key in keys:
        doc = json.loads((ROOT / (key + ".json")).read_text(encoding="utf-8"))
        for rel, digest in doc["files"].items():
            if "espeak-ng-data" not in Path(rel).parts:
                continue
            path = ROOT / rel
            other = seen.setdefault(digest, path)
            if path == other or path.samefile(other):
                continue
            temp = path.with_suffix(path.suffix + ".sharing")
            try:
                temp.hardlink_to(other)
                temp.replace(path)
                saved += path.stat().st_size
            except OSError:
                # ReFS/FAT/cloud or a read-only index may not support hard links.
                continue
    print(f"Saved {saved:,} bytes of shared phonemizer data.")


if __name__ == "__main__":
    setup()
    keys = sys.argv[1:] or list(FILES)
    with cf.ThreadPoolExecutor(3) as pool:
        list(pool.map(install, keys))
    share_data(keys)
