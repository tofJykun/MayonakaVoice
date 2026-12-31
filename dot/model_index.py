"""Small ONNX indexes with read-only references into the *same* installed model.

No precision changes or second copy of the weights. Only inline, fixed-size raw
tensors in the main graph may be replaced. The original file is never edited.
"""
from __future__ import annotations

import contextlib
import math
import mmap
import os
from pathlib import Path
import secrets

_MIN_WEIGHT = 64 * 1024
_MAX_INDEX = 20 * 1024**2
_MAX_MODEL = 768 * 1024**2
_BYTES = {1:4, 2:1, 3:1, 4:2, 5:2, 6:4, 7:8, 9:1, 10:2, 11:8, 12:4, 13:8, 16:2}


class NotIndexed(ValueError):
    """Not a supported standalone, embedded-data model."""


def _number(data, pos, stop):
    n = 0
    for shift in range(0, 70, 7):
        if pos >= stop:
            break
        byte = data[pos]
        pos += 1
        if shift == 63 and byte > 1:
            raise NotIndexed("Oversized integer")
        n |= (byte & 127) << shift
        if byte < 128:
            return n, pos
    raise NotIndexed("Truncated or oversized integer")


def _fields(data, start, end):
    pos = start
    count = 0
    while pos < end:
        count += 1
        if count > 100000:
            raise NotIndexed("Unexpected field count")
        mark = pos
        tag, pos = _number(data, pos, end)
        key, wire = tag >> 3, tag & 7
        if not 0 < key < 2**29 or wire not in (0, 1, 2, 5):
            raise NotIndexed("Unsupported field")
        if wire == 0:
            value, pos = _number(data, pos, end)
        else:
            if wire == 2:
                length, pos = _number(data, pos, end)
            else:
                length = 4 if wire == 5 else 8
            value = pos
            pos += length
            if pos > end:
                raise NotIndexed("Field outside model")
        yield key, wire, mark, value, pos


def _varint(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def _field(key, value):
    return _varint((key << 3) | 2) + _varint(len(value)) + value


def _entry(key, value):
    return _field(13, _field(1, key) + _field(2, value))


def _tensor(data, start, end, name):
    raw = None
    location = None
    dims = []
    dtype = None
    for key, wire, mark, value, stop in _fields(data, start, end):
        if key == 1 and wire == 0:
            if len(dims) >= 16:
                raise NotIndexed("Too many tensor dimensions")
            dims.append(value)
        elif key == 1 and wire == 2:
            while value < stop:
                dimension, value = _number(data, value, stop)
                dims.append(dimension)
                if len(dims) > 16:
                    raise NotIndexed("Too many tensor dimensions")
        elif key == 2 and wire == 0 and dtype is None:
            dtype = value
        elif key == 9 and wire == 2 and raw is None:
            raw = (mark, value, stop)
        elif key == 14 and wire == 0 and value == 0 and location is None:
            location = (mark, stop)
        elif key in (1, 2, 9, 13, 14):
            raise NotIndexed("External or ambiguous weights")
    if not raw or raw[2] - raw[1] < _MIN_WEIGHT:
        return None
    mark, offset, stop = raw
    size = stop - offset
    if (len(dims) > 16 or any(not 0 < dim <= _MAX_MODEL for dim in dims)
            or math.prod(dims) * _BYTES.get(dtype, 0) != size
            or end - start - size > 8192):
        raise NotIndexed("Unexpected tensor shape")
    # TensorProto.external_data: location, offset and length. The filename
    # comes from our open file, never from a plugin's header or other path.
    first, last = data[start:mark], data[stop:end]
    if location:
        a, b = location
        if a < mark:
            first = data[start:a] + data[b:mark]
        else:
            last = data[stop:a] + data[b:end]
    return (first + last + _entry(b"location", name)
            + _entry(b"offset", str(offset).encode("ascii"))
            + _entry(b"length", str(size).encode("ascii")) + b"\x70\x01")


def _append(dest, data, start, stop):
    if len(dest) + stop - start > _MAX_INDEX:
        raise NotIndexed("Too much non-weight data")
    dest.extend(data[start:stop])


def compact(data, name, offset=0, size=None):
    """Index one embedded ModelProto. Offsets are absolute in its backing file."""
    if not name or name in (".", "..") or any(s in name for s in ("/", "\\", ":", "\x00")):
        raise NotIndexed("Expected a plain filename")
    path = name.encode("utf8")
    size = size if size is not None else len(data)-offset
    if not 0 < size <= _MAX_MODEL or offset < 0 or offset+size > len(data):
        raise NotIndexed("Invalid model bounds")
    result = bytearray()
    found = 0
    graphs = 0
    for key, wire, mark, start, end in _fields(data, offset, offset+size):
        if key != 7 or wire != 2:
            _append(result, data, mark, end)
            continue
        graphs += 1
        if graphs != 1:
            raise NotIndexed("Multiple graphs")
        graph = bytearray()
        for field, w, tag, a, b in _fields(data, start, end):
            if field == 5 and w == 2:
                tensor = _tensor(data, a, b, path)
                if tensor is not None:
                    found += 1
                    if len(graph)+len(tensor)+10 > _MAX_INDEX:
                        raise NotIndexed("Too many weights")
                    graph.extend(_field(5, tensor))
                    continue
            _append(graph, data, tag, b)
        if len(result) + len(graph) + 10 > _MAX_INDEX:
            raise NotIndexed("Oversized graph")
        result.extend(_field(7, graph))
    if not found:
        raise NotIndexed("No externalizable weights")
    return result


@contextlib.contextmanager
def on_disk(path):
    """Keep a tiny temporary graph next to its backing file until Sherpa has loaded it."""
    path = Path(path)
    output = None
    try:
        try:
            with path.open("rb") as f:
                size = os.fstat(f.fileno()).st_size
                if not 0 < size <= _MAX_MODEL:
                    raise NotIndexed("Size outside supported range")
                with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    graph = compact(data, path.name)
            # On Windows tempfile can retry an ACL denial thousands of times.
            # Try exactly once, with exclusive creation. A denied or read-only
            # location simply keeps the normal model loading path.
            candidate = path.with_name(".mv-weights-" + secrets.token_hex(16) + ".onnx")
            with candidate.open("xb") as out:
                output = candidate
                if out.write(graph) != len(graph):
                    raise OSError("Incomplete graph index")
            del graph
        except (NotIndexed, OSError, BufferError, UnicodeError):
            yield path
        else:
            yield output
    finally:
        if output:
            with contextlib.suppress(OSError):
                output.unlink(missing_ok=True)
