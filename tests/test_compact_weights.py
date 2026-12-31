"""Exercise the lossless ONNX index with synthetic weights, without loading a model."""
import hashlib
from pathlib import Path
import pytest

from dot import model_index as mi

WEIGHT = bytes(range(256)) * 256
field = mi._field
number = mi._varint


def tensor(*, dims=None, location=b"", extra=b"", data=WEIGHT, dtype=1):
    if dims is None:
        dims = field(1, number(128) * 2)
    return (dims + b"\x10" + number(dtype) + field(8, b"example") + location
            + field(9, data) + extra)


def model(*tensors):
    return b"\x08\x08" + field(7, field(2, b"my graph") + b"".join(field(5, t) for t in tensors))


def parts(data, tag):
    return [data[first:end] for key, wire, _, first, end in mi._fields(data, 0, len(data))
            if key == tag and wire == 2]


@pytest.mark.parametrize("leading,trailing", [(b"",b""), (b"\x70\x00",b""), (b"",b"\x70\x00")])
def test_weight_offsets_are_absolute_and_original_data_unchanged(leading, trailing):
    other = tensor(data=b"small", dtype=2, dims=b"\x08\x05")
    packed = tensor(location=leading, extra=trailing)
    unpacked = tensor(dims=(b"\x08" + number(128)) * 2, data=WEIGHT[::-1])
    raw = model(packed, other, unpacked)
    source = b"voma\x00header" + raw + b"private trailer"
    digest = hashlib.sha256(source).digest()
    name = "本机声源.voma"
    idx = mi.compact(source, name, len(b"voma\x00header"), len(raw))
    assert len(idx) < 512 and b"my graph" in idx
    graph, = parts(idx, 7)
    a, b, c = parts(graph, 5)
    assert b == other
    for new, original in ((a, WEIGHT), (c, WEIGHT[::-1])):
        assert not parts(new, 9)
        assert [v for k, w, _, v, _ in mi._fields(new,0,len(new)) if (k,w)==(14,0)] == [1]
        entries = {bytes(parts(e, 1)[0]): bytes(parts(e, 2)[0]) for e in parts(new, 13)}
        assert entries[b"location"] == name.encode("utf8")
        offset, size = int(entries[b"offset"]), int(entries[b"length"])
        assert size == len(original) and source[offset:offset+size] == original
    assert hashlib.sha256(source).digest() == digest


@pytest.mark.parametrize("payload", [
    b"", b"\x7f", b"\x00", b"\x80"*12, b"\x3a\xff", b"\x09\xff",
    model(), model(tensor(data=b"abc")), model(tensor())[:-1],
    model(tensor(extra=field(9, WEIGHT))), model(tensor(extra=field(13,b""))),
    model(tensor(location=b"\x70\x01")), model(tensor(location=b"\x70\x00"*2)),
    model(tensor(dims=b"\x08\x01")), model(tensor(dims=b"\x08\x01"*17)),
    model(tensor(dims=field(1,b"\x01"*17))), model(tensor(dims=b"\x08\x00")),
    model(tensor(dtype=8)), model(tensor()) + model(tensor()), model(tensor(extra=b"\x10\x01")),
    b"\x08" + b"\x80" * 9 + b"\x02" + model(tensor()),
])
def test_ambiguous_malformed_or_unsupported_graphs_fall_back(payload):
    with pytest.raises(mi.NotIndexed):
        mi.compact(payload, "original.onnx")


@pytest.mark.parametrize("name", ["", ".", "..", "p/q", "p\\q", "C:x", "v\x00x"])
def test_reference_must_be_a_single_filename(name):
    with pytest.raises(mi.NotIndexed):
        mi.compact(model(tensor()), name)


def test_refuse_wrong_slice_or_oversized_metadata(monkeypatch):
    data = model(tensor())
    for start, size in ((-1,2), (0,0), (0,len(data)+1), (4,len(data))):
        with pytest.raises(mi.NotIndexed):
            mi.compact(data, "one.voma", start, size)
    monkeypatch.setattr(mi, "_MAX_INDEX", 50)
    with pytest.raises(mi.NotIndexed):
        mi.compact(data, "one.voma")


def test_read_only_model_folder_attempts_once(tmp_path, monkeypatch):
    path = tmp_path / "model.onnx"
    path.write_bytes(model(tensor()))
    opened = []
    real_open = Path.open
    def restricted(self, mode="r", *args, **kwargs):
        if mode == "xb":
            opened.append(self)
            raise PermissionError("Read-only location")
        return real_open(self, mode, *args, **kwargs)
    monkeypatch.setattr(Path,"open",restricted)
    with mi.on_disk(path) as actual:
        assert actual == path
    assert len(opened) == 1 and list(tmp_path.iterdir()) == [path]


def test_index_lifetime_and_exclusive_creation_on_collisions(tmp_path, monkeypatch):
    path = tmp_path / "my graph.onnx"
    path.write_bytes(model(tensor()))
    with mi.on_disk(path) as index:
        assert index.parent == path.parent and index != path
        assert index.read_bytes() == mi.compact(path.read_bytes(), path.name)
        assert index.name.startswith(".mv-weights-")
        monkeypatch.setattr(mi.secrets, "token_hex", lambda n: index.stem.removeprefix(".mv-weights-"))
        with mi.on_disk(path) as second:
            assert second == path
        assert index.is_file()
    assert not index.exists()
    with pytest.raises(OSError, match="bad loader"):
        with mi.on_disk(path) as index:
            assert index != path
            raise OSError("bad loader")
    assert not index.exists()
    assert path.read_bytes() == model(tensor())
