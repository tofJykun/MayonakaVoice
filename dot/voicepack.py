"""Single-file voice packs, with no extraction step and no executable Python plug-ins.

A v1 pack starts with one ONNX ModelProto metadata entry (field 14). For an independent
neural voice the original ONNX graph follows verbatim. ONNX Runtime and sherpa-onnx can
therefore open the .voma path directly. Shared-engine voices carry their speaker ID
and a 256-float portable OpenVoice embedding instead of duplicating a common graph.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import dataclass
import errno
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from threading import RLock

KEY = b"io.dot.voice.v1"
MAX_METADATA = 32768
MAX_MODEL = 512 * 1024 * 1024
STYLE_BYTES = 510 * 256 * 4
ID = re.compile(r"(rvc|sovits|gsv|bvp|openvoice|cast|fanchen|piper|kokoro|melo|yue|profile|niao|google|volc):([a-z0-9_-]{1,64})")
PAYLOADS = ("onnx", "kokoro", "niao", "gsv", "bvp")
GROUPS = ("vocaloid", "kamitsubaki", "chinese", "creator", "character", "piper", "kokoro", "fanchen",
          "custom", "editing", "google")
_LOCK = RLock()


def folder(home):
    return Path(home) / "Voices"


def managed(home):
    return (Path(home) / "voma-v1.json").is_file()


def _size(value):
    payload = bytearray()
    while value >= 128:
        payload.append((value & 127) | 128)
        value >>= 7
    payload.append(value)
    return bytes(payload)


def _blob(data):
    return _size(len(data)) + data


def _head(meta):
    value = json.dumps(meta, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    entry = b"\x0a" + _blob(KEY) + b"\x12" + _blob(value)
    if len(entry) > MAX_METADATA:
        raise ValueError("Voice metadata too large")
    return b"\x72" + _blob(entry)


def _read_size(f):
    n = 0
    for shift in (0, 7, 14):
        raw = f.read(1)
        if not raw:
            break
        n |= (raw[0] & 127) << shift
        if raw[0] < 128 and n <= MAX_METADATA:
            return n
    raise ValueError("Incomplete or oversized VOMA voice header")


def checksum(path, offset=0):
    with Path(path).open("rb") as f:
        f.seek(offset)
        return hashlib.file_digest(f, "sha256").hexdigest()


def _fingerprint(path):
    s = path.stat()
    return s.st_mtime_ns, s.st_size, s.st_ino


def _validate(meta):
    if not isinstance(meta, dict) or type(meta.get("version")) is not int or meta["version"] != 1:
        raise ValueError("Unknown .voma version")
    if not ID.fullmatch(str(meta.get("id", ""))) or meta.get("group") not in GROUPS:
        raise ValueError("Invalid speaker ID or group")
    if "speech_protocol" in meta or "speech_alignment" in meta:
        from .phrasing import speech_protocol
        speech_protocol(meta)
    for lang in ("zh", "en"):
        name = meta.get(lang)
        if not isinstance(name, str) or not name.strip() or len(name) > 88 or not name.isprintable():
            raise ValueError("Invalid voice display name")
    family, code = meta["id"].split(":")
    if type(meta.get("order", 5000)) is not int or not 0 <= meta.get("order", 5000) < 1000000:
        raise ValueError("Invalid voice order")
    if meta.get("lang") is not None and not re.fullmatch("[a-z]{2,3}", meta["lang"]):
        raise ValueError("Invalid language")
    kind = meta.get("kind")
    if kind in PAYLOADS:
        if not re.fullmatch("[0-9a-f]{64}", str(meta.get("sha256", ""))) or type(meta.get("size")) is not int:
            raise ValueError("Missing model size or checksum")
    if kind == "bvp":
        parts = meta.get("blocks")
        bounds = ((100_000, 8_000_000), (100_000_000, 290_000_000),
                  (10_000_000, 95_000_000), (90_000_000, 300_000_000))
        if (family != "bvp" or meta.get("architecture") != "BertVITS2pp" or meta.get("sample_rate") != 44100
                or not isinstance(parts, list) or len(parts) != len(bounds)
                or any(type(n) is not int or not lo <= n <= hi for n,(lo,hi) in zip(parts,bounds))
                or sum(parts) != meta["size"] or meta["size"] > 640*1024**2):
            raise ValueError("Invalid BertVITS2pp file layout")
    elif kind == "gsv":
        if (family!="gsv" or meta.get("architecture")!="v2Pro" or meta.get("sample_rate")!=32000
                or meta.get("cache_layout") not in (None,"bounded")):
            raise ValueError("Invalid v2Pro architecture")
        n=meta.get("semantic_bytes")
        if (type(n) is not int or not 1_000_000<=n<=350_000_000 or
                not 1_000_000<=meta["size"]-n<=340_000_000 or meta["size"]>MAX_MODEL):
            raise ValueError("Invalid v2Pro models")
        for field,limit,vocabulary in (("phones",144,732),("codes",330,1024)):
            ids=meta.get(field)
            if not isinstance(ids,list) or not 5<=len(ids)<=limit or not all(
                    type(i) is int and 0<=i<vocabulary for i in ids):
                raise ValueError("Invalid v2Pro reference features")
        phone_map=meta.get("syllables")
        if not isinstance(phone_map,dict) or not 400<=len(phone_map)<=460:
            raise ValueError("Invalid v2Pro pronunciation table")
        if not all(type(phone_map.get(v)) is int and 0<=phone_map[v]<732 for v in ",.!?"):
            raise ValueError("Invalid punctuation IDs")
        for k,ids in phone_map.items():
            if k in (",",".","!","?"):
                continue
            if not re.fullmatch(r"[a-z]{1,8}",k) or not isinstance(ids,list) or len(ids)!=6 or not all(
                    type(i) is int and 0<=i<732 for i in ids):
                raise ValueError("Invalid Mandarin phone IDs")
        if not meta.get("embedding"):
            raise ValueError("Missing portable cross-language voice")
    elif kind == "kokoro":
        if family != "kokoro" or not code.isdigit() or int(code) >= 103 or meta["size"] != STYLE_BYTES:
            raise ValueError("Invalid Kokoro voice")
    elif kind == "niao":
        if family != "niao" or not 1024 <= meta["size"] <= 128*1024*1024:
            raise ValueError("Invalid NIAONiao voicebank")
    elif kind == "onnx":
        if family not in ("rvc", "sovits", "cast", "piper"):
            raise ValueError("Invalid neural voice family")
        if family in ("piper", "cast"):
            from .library import CAST, PIPER
            if code not in (PIPER if family == "piper" else CAST):
                raise ValueError("Unknown phoneme or speaker configuration")
        if not 1_000_000 <= meta["size"] <= MAX_MODEL:
            raise ValueError("Invalid ONNX graph size")
        if family == "rvc":
            if meta.get("sample_rate") not in (32000, 40000, 48000) or meta.get("rvc_version", "v2") != "v2":
                raise ValueError("Unsupported RVC configuration")
            if type(meta.get("semitones", 0)) not in (float, int) or not -12 <= meta.get("semitones", 0) <= 12:
                raise ValueError("Invalid RVC pitch")
            if type(meta.get("speaker", 0)) is not int or not 0 <= meta.get("speaker", 0) < 2048:
                raise ValueError("Invalid RVC speaker")
        if family == "sovits" and code != "milky_green":
            raise ValueError("Unsupported SoVITS configuration")
    elif kind == "profile":
        if family not in ("openvoice", "profile", "kokoro", "fanchen", "melo", "yue"):
            raise ValueError("Unsupported reference profile")
        if family in ("kokoro", "fanchen", "melo", "yue"):
            limits = {"kokoro": 103, "fanchen": 187, "melo": 1, "yue": 1}
            if not code.isdigit() or not 0 <= int(code) < limits[family]:
                raise ValueError("Unsupported speaker index")
    elif kind == "service":
        from .services import CATALOG
        spec = CATALOG.get(meta["id"])
        if not spec or meta != {"version":1,**spec.metadata(meta["id"],meta.get("order",5000))}:
            raise ValueError("Unsupported voice service")
    else:
        raise ValueError("Unknown voice type")
    if meta.get("embedding") or kind == "profile":
        raw = base64.b64decode(meta["embedding"], validate=True)
        if len(raw) != 1024 or hashlib.sha256(raw).hexdigest() != meta.get("embedding_sha256"):
            raise ValueError("Invalid voice embedding")
        values = struct.unpack("<256f", raw)
        if not any(values) or not all(math.isfinite(n) and abs(n) < 1000 for n in values):
            raise ValueError("Invalid voice embedding values")
    if type(meta.get("f0", 0)) not in (int, float) or not 0 <= meta.get("f0", 0) <= 900:
        raise ValueError("Invalid voice pitch")


@dataclass(frozen=True)
class Pack:
    path: Path
    meta: dict
    offset: int
    fingerprint: tuple

    @property
    def key(self):
        return self.meta["id"]

    def verify(self):
        if self.fingerprint != _fingerprint(self.path):
            raise ValueError("Voice changed on disk. Refresh the voice list.")
        if self.meta["kind"] in PAYLOADS:
            _verified(self.path, self.fingerprint, self.offset, self.meta["sha256"])
        return self.path

    def vector(self):
        import numpy as np
        raw = base64.b64decode(self.meta["embedding"], validate=True)
        arr = np.frombuffer(raw, dtype="<f4").reshape(1, 256, 1).copy()
        if not np.isfinite(arr).all() or not np.any(arr):
            raise ValueError("Unusable speaker profile")
        return arr


@lru_cache(maxsize=192)
def _verified(path, fingerprint, offset, expected):
    if checksum(path, offset) != expected:
        raise ValueError("Voice model failed its checksum")
    return True


@lru_cache(maxsize=1536)
def _read(path, fingerprint):
    import io
    with path.open("rb") as src:
        if src.read(1) != b"\x72":
            raise ValueError("Not a VOMA voice")
        data = src.read(_read_size(src))
        offset = src.tell()
    buf = io.BytesIO(data)
    if buf.read(1) != b"\x0a" or buf.read(_read_size(buf)) != KEY or buf.read(1) != b"\x12":
        raise ValueError("Invalid VOMA voice header")
    value = buf.read(_read_size(buf))
    if buf.read(1):
        raise ValueError("Extra VOMA voice metadata")
    meta = json.loads(value)
    _validate(meta)
    if _head(meta) != b"\x72" + _blob(data):
        raise ValueError("Non-canonical VOMA voice header")
    if fingerprint[1] - offset != (meta["size"] if meta["kind"] in PAYLOADS else 0):
        raise ValueError("Incomplete voice file")
    return Pack(path, meta, offset, fingerprint)


def read(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a single voice file")
    return _read(path, _fingerprint(path))


def write(dest, metadata, *, model=None, vector=None, style=None, replace=False):
    import numpy as np
    dest = Path(dest)
    if dest.suffix.lower() != ".voma" or (dest.exists() and not replace):
        raise FileExistsError(str(dest))
    meta = {"version": 1, **metadata}
    if style is not None:
        if model is not None:
            raise ValueError("Expected a single model")
        meta.update(kind="kokoro", size=len(style), sha256=hashlib.sha256(style).hexdigest())
    elif isinstance(model,tuple) and meta.get("kind") in ("gsv", "bvp"):
        if len(model) != (2 if meta["kind"] == "gsv" else 4):
            raise ValueError("Wrong number of files for the selected voice engine")
        model=tuple(Path(p) for p in model)
        digest=hashlib.sha256()
        for graph in model:
            with graph.open("rb") as src:
                for block in iter(lambda:src.read(2**20),b""):
                    digest.update(block)
        sizes = [p.stat().st_size for p in model]
        meta.update(size=sum(sizes), sha256=digest.hexdigest())
        if meta["kind"] == "gsv":
            meta["semantic_bytes"] = sizes[0]
        else:
            meta["blocks"] = sizes
    elif model:
        model = Path(model)
        meta.update(kind="niao" if meta.get("kind") == "niao" else "onnx",
                    size=model.stat().st_size, sha256=checksum(model))
    elif meta.get("kind") != "service":
        meta["kind"] = "profile"
    if vector is not None:
        arr = np.asarray(vector, dtype="<f4")
        if arr.size != 256 or not np.isfinite(arr).all() or not np.any(arr):
            raise ValueError("Bad template")
        raw = arr.tobytes()
        meta.update(embedding=base64.b64encode(raw).decode("ascii"),
                    embedding_sha256=hashlib.sha256(raw).hexdigest())
    _validate(meta)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Same-volume, atomic install. A scanner never sees a half-written plug-in.
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".voice-", suffix=".part", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(_head(meta))
            if style is not None:
                stream.write(style)
            elif model:
                for graph in model if isinstance(model,tuple) else [model]:
                    with graph.open("rb") as src:
                        shutil.copyfileobj(src, stream, 2**20)
        read(temp).verify()
        if not replace and dest.exists():
            raise FileExistsError(str(dest))
        if replace:
            temp.replace(dest)
        else:
            temp.rename(dest)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    clear()
    return read(dest)


@lru_cache(maxsize=6)
def _index(root, modified):
    result = {}
    rejected = []
    for path in sorted(root.glob("*.voma"), key=lambda p: p.name.casefold()):
        try:
            item = read(path)
            if item.key in result:
                raise ValueError("Duplicate speaker ID")
            result[item.key] = item
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError, OSError) as exc:
            rejected.append((path.name, str(exc)[:120]))
    return result, rejected


def scan(home):
    root = folder(home)
    with _LOCK:
        try:
            return _index(root, root.stat().st_mtime_ns)
        except OSError:
            return {}, []


def clear():
    with _LOCK:
        _index.cache_clear()
        _verified.cache_clear()
        _read.cache_clear()


def get(home, key):
    return scan(home)[0].get(key)


def graph(home, key, fallback):
    pack = get(home, key)
    if pack is not None and pack.meta["kind"] == "onnx":
        return pack.verify()
    return fallback


def _verified_original(original, rows, expected_rows):
    """Reuse a full installation only when every installed style matches its own slot."""
    if not expected_rows or len(rows) != expected_rows or any(sid != i for i,(sid,_) in enumerate(rows)):
        return False
    try:
        before = _fingerprint(original)
        if before[1] != len(rows)*STYLE_BYTES:
            return False
        with original.open("rb") as source:
            for _, pack in rows:
                # Do not let a valid original hide a corrupt or replaced plug-in.
                pack.verify()
                if hashlib.sha256(source.read(STYLE_BYTES)).hexdigest() != pack.meta["sha256"]:
                    return False
        return before == _fingerprint(original)
    except OSError:
        # A missing original is normal in the portable edition.
        return False


@contextmanager
def speaker_bank(home, original, *, expected_rows=None):
    """Use a matching full table or assemble only the installed styles."""
    original = Path(original)
    rows = sorted((int(k.split(":")[1]), pack) for k, pack in scan(home)[0].items()
                  if pack.meta["kind"] == "kokoro")
    if not rows:
        if not original.is_file():
            raise ValueError("Add at least one Kokoro .voma file to Voices.")
        yield original, {}
        return
    if expected_rows is not None and not len(rows) <= expected_rows <= 103:
        raise ValueError("Unexpected speaker table size")
    if _verified_original(original, rows, expected_rows):
        yield original, {sid:sid for sid,_ in rows}
        return
    temporary = None
    mapping = {}
    try:
        from .paths import DATA
        cache = DATA / "runtime"
        size = (expected_rows or len(rows))*STYLE_BYTES
        try:
            cache.mkdir(exist_ok=True, parents=True)
            if shutil.disk_usage(cache).free < size:
                raise OSError(errno.ENOSPC, "Not enough space for the speaker table")
            with tempfile.NamedTemporaryFile(dir=cache, prefix=".mv-bank-", suffix=".bin", delete=False) as stream:
                temporary = Path(stream.name)
                for sid, pack in rows:
                    with pack.verify().open("rb") as src:
                        src.seek(pack.offset)
                        buf = src.read(STYLE_BYTES)
                    if len(buf) != STYLE_BYTES or hashlib.sha256(buf).hexdigest() != pack.meta["sha256"]:
                        raise ValueError("Kokoro style data changed during load")
                    mapping[sid] = len(mapping)
                    stream.write(buf)
                # Native graphs require a fixed float count. Unused rows are
                # zero placeholders and are never added to speaker_map.
                if expected_rows is not None:
                    stream.truncate(size)
            if temporary.stat().st_size != size:
                raise ValueError("Incomplete speaker table")
        except OSError as exc:
            if exc.errno != errno.ENOSPC and getattr(exc,"winerror",None) not in (39,112):
                raise
            needed = math.ceil(size / 2**20)
            raise RuntimeError(
                f"磁盘空间不足。请在 {cache.drive or cache.name} 留出至少 {needed} MiB，重试朗读。"
                f" / Low disk space. Free at least {needed} MiB on {cache.drive or cache.name} and retry speech."
            ) from exc
        yield temporary, mapping
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def speaker_index(mapping, sid):
    """Prefer the requested voice, then a same-register base for a converter."""
    if not mapping:
        return sid
    if sid in mapping:
        return mapping[sid]
    return next((n for key, n in mapping.items() if (key >= 58) == (sid >= 58)), 0)


def list_voices(home, en=False, services=False):
    entries = scan(home)[0]
    def order(item):
        key, pack = item
        special = {"kokoro:3": -2, "kokoro:58": -1}
        return special.get(key, GROUPS.index(pack.meta["group"])), int(pack.meta.get("order", 5000)), key
    return {k: p.meta["en" if en else "zh"] for k, p in sorted(entries.items(), key=order)
            if services or p.meta["kind"] != "service"}
