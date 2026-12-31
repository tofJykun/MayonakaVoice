"""Inspect the plain FreeArc file directory of the user's Ling installer as data.

Reads the last 32 KiB of the extracted archive. Never runs an installer or
opens a proprietary voicebank, and supports only its known plain directory.
Format: https://github.com/Bulat-Ziganshin/FA/blob/master/FreeArc-archive-format.md
"""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parents[1]
SHA = "bc914946f1fb8254aa352c6ae750b87be8f18134ea2572172aaf245a49ab139f"


class Fields:
    def __init__(self, data):
        self.source = data
        self.pos = 0

    def take(self, n):
        if n < 0 or self.pos + n > len(self.source):
            raise ValueError("Incomplete archive directory")
        self.pos += n
        return self.source[self.pos-n:self.pos]

    def number(self):
        prefix = self.source[self.pos]
        n = 0
        while prefix & 1:
            n += 1
            prefix >>= 1
        v = int.from_bytes(self.take(n+1), "little")
        return v >> min(8, n+1)

    def string(self):
        end = self.source.index(0, self.pos)
        return self.take(end+1-self.pos)[:-1].decode("ascii")

    def word(self):
        return struct.unpack("<I", self.take(4))[0]


def directory(path):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SHA:
            raise ValueError("Different installer. Inspect the archive separately")
        stream.seek(-32768, 2)
        tail = stream.read()
    pos = tail.rfind(b"ArC\x01\x06")
    if pos < 0:
        raise ValueError("No directory")
    desc = Fields(tail[pos+5:])
    if desc.string() != "lzma:1mb:normal:bt4:32":
        raise ValueError("Unsupported archive directory")
    size, stored, checksum = desc.number(), desc.number(), desc.word()
    if desc.word() != zlib.crc32(tail[pos:pos+5+desc.pos-4]) or not (0 < stored <= pos and 0 < size <= 8192):
        raise ValueError("Invalid descriptor")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[dict(id=lzma.FILTER_LZMA1,dict_size=1<<20)])
    plain = decoder.decompress(tail[pos-stored:pos], max_length=size+1)
    if len(plain) != size or zlib.crc32(plain) != checksum:
        raise ValueError("Bad directory checksum")
    data = Fields(plain)
    count = data.number()
    blocks = [data.number() for _ in range(count)]
    methods = [data.string() for _ in blocks]
    if count != 3 or sum(blocks) != 5 or any("crypt" in m for m in methods):
        raise ValueError("Unexpected block layout")
    for _ in range(2*count):
        data.number()
    folders = [data.string() for _ in range(data.number())]
    files = [data.string() for _ in range(sum(blocks))]
    directories = [data.number() for _ in files]
    sizes = [data.number() for _ in files]
    for _ in files:
        data.word()
    flags = data.take(len(files))
    checksums = [data.word() for _ in files]
    if any(i >= len(folders) for i in directories) or data.take(1) != b"\0" or data.pos != len(plain):
        raise ValueError("Incomplete parse")
    rows = [dict(name=n, bytes=s, crc32=f"{crc:08x}") for n,s,flag,crc in zip(files,sizes,flags,checksums) if not flag]
    if {Path(r["name"]).suffix for r in rows} != {".vvd",".ddb",".ddi"}:
        raise ValueError("Review unexpected members")
    return dict(format="VOCALOID3 Chinese library", source="Yuezheng_Ling.rar", inner_sha256=SHA,
                directory_crc_verified=True, installer_executed=False, payloads_extracted=False,
                files=rows, direct_audio_files=0, compatible_tts_models=0)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bin", type=Path)
    report = directory(cli.parse_args().bin)
    (ROOT / "reports/ling-source.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    print(report["files"])
