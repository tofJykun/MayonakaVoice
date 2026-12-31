"""Install optional shared language engines and GPU runtime files from pinned upstream packages."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
from urllib.parse import urlparse
import urllib.request
import zipfile

from .voicepack import checksum


class Cancelled(Exception):
    pass


@lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).resolve().parents[1] / "assets/component-pins.json"
    return json.loads(path.read_bytes())


def within(root, key):
    rel = PurePosixPath(key)
    if rel.is_absolute() or ".." in rel.parts or "\\" in key or ":" in key or not rel.parts:
        raise ValueError(f"Bad installation path {key}")
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"Installation path outside selected folder {key}")
    return path


def matches(path, item, *, hashes=False):
    return path.is_file() and path.stat().st_size == item["bytes"] and (
        not hashes or checksum(path) == item["sha256"])


def missing(home, kinds=("languages", "gpu"), *, hashes=False, packages=None):
    """Use only the application resource, never an installer or URL supplied by a voice."""
    result = []
    for package in catalog() if packages is None else packages:
        if package["category"] not in kinds:
            continue
        if not all(matches(within(home, f["name"]), f, hashes=hashes) for f in package["files"]):
            result.append(package)
    return result


def estimate(packages):
    download = sum(p["bytes"] for p in packages)
    storage = sum(q["bytes"] for p in packages for q in p["files"])
    return download, storage + max((p["bytes"] for p in packages), default=0)


def _check(event):
    if event.is_set():
        raise Cancelled()


def _download(package, dest, event, progress):
    if matches(dest, package, hashes=True):
        progress(package["bytes"])
        return
    url = package["url"]
    remote = urlparse(url)
    if remote.scheme != "https" or remote.hostname not in (
            "huggingface.co", "github.com", "files.pythonhosted.org"):
        raise ValueError("Unknown component origin")
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/curl.exe"
    length = package["bytes"]
    for attempt in range(3):
        _check(event)
        if dest.exists() and dest.stat().st_size >= length:
            dest.unlink()
        error = None
        try:
            if os.name == "nt" and system.is_file():
                cmd = [str(system), "-q", "--fail", "--silent", "--location", "--proto", "=https",
                       "--proto-redir", "=https", "--connect-timeout", "18", "--max-time", "1800",
                       "--speed-limit", "100", "--speed-time", "35", "--output", str(dest)]
                if dest.exists() and dest.stat().st_size:
                    cmd += ["--continue-at", "-"]
                with subprocess.Popen([*cmd, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                    try:
                        while proc.poll() is None:
                            _check(event)
                            if dest.exists():
                                n = dest.stat().st_size
                                if n > length:
                                    raise OSError("Unrecognized package length")
                                progress(n)
                            event.wait(.15)
                    finally:
                        if proc.poll() is None:
                            proc.terminate()
                    if proc.returncode:
                        if proc.returncode in (33, 36, 22):
                            dest.unlink(missing_ok=True)
                        raise OSError(f"Download failed (curl {proc.returncode})")
            else:
                req = urllib.request.Request(url, headers={"User-Agent":"MayonakaVoice/1"})
                with urllib.request.urlopen(req,timeout=35) as response, dest.open("wb") as out:
                    if urlparse(response.geturl()).scheme != "https":
                        raise OSError("HTTPS required")
                    while block := response.read(256 * 1024):
                        _check(event)
                        if out.tell()+len(block) > length:
                            raise OSError("Unrecognized package length")
                        out.write(block)
                        progress(out.tell())
            _check(event)
            if matches(dest, package, hashes=True):
                progress(length)
                return
            dest.unlink(missing_ok=True)
            raise OSError("Package integrity check failed")
        except OSError as exc:
            error = exc
        if attempt < 2:
            event.wait(.4 * (attempt+1))
    raise OSError(f"{package['key']} · {error}")


def _unpack(home, archive, package, event, directory):
    """Allowlisted regular files only. Verify each member before changing its destination."""
    wanted = {f["member"]: f for f in package["files"]}
    pending = []

    def store(member, stream, size):
        _check(event)
        item = wanted.pop(member)
        if item["bytes"] != size:
            raise ValueError("Installer member size mismatch: "+member)
        output = within(home, item["name"])
        if matches(output, item, hashes=True):
            return
        target = directory / str(len(pending))
        digest = hashlib.sha256()
        with target.open("xb") as f:
            while chunk := stream.read(1024*1024):
                _check(event)
                if f.tell()+len(chunk) > size:
                    raise ValueError("Member size exceeds package manifest")
                digest.update(chunk)
                f.write(chunk)
        if digest.hexdigest() != item["sha256"] or target.stat().st_size != size:
            raise ValueError("Installer member checksum mismatch: "+member)
        pending.append((target, item["name"]))

    if package["extract"] == "wheel":
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                _check(event)
                if info.filename in wanted:
                    if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                        raise ValueError("Not a regular file")
                    with z.open(info) as src:
                        store(info.filename,src,info.file_size)
    elif package["extract"] == "bz2":
        with tarfile.open(archive, "r|bz2", bufsize=512*1024) as t:
            for info in t:
                _check(event)
                name = str(PurePosixPath(info.name))
                if name in wanted:
                    if not info.isfile() or info.issym() or info.islnk():
                        raise ValueError("Not a regular file")
                    with t.extractfile(info) as src:
                        store(name,src,info.size)
                if not wanted:
                    break
    elif package["extract"] == "raw" and len(wanted)==1:
        with archive.open("rb") as src:
            store(next(iter(wanted)),src,archive.stat().st_size)
    else:
        raise ValueError("Unexpected package type")
    if wanted:
        raise ValueError("Missing installer member: "+next(iter(wanted)))
    _check(event)
    for staged, rel in pending:
        target = within(home, rel)
        target.parent.mkdir(exist_ok=True,parents=True)
        staged.replace(target)


def install(home, packages, event=None, notify=None, *, save_cache=False):
    """Resume partial downloads and leave unrelated files and voice plugins untouched."""
    home = Path(home)
    event = event or threading.Event()
    notify = notify or (lambda *args: None)
    if not packages:
        return
    if not home.is_dir():
        raise FileNotFoundError(home)
    total, required = estimate(packages)
    if shutil.disk_usage(home).free < required + (total if save_cache else 0):
        raise OSError("Insufficient free space")
    cache = within(home,".mayonaka-download")
    cache.mkdir(exist_ok=True)
    completed = 0
    for package in packages:
        _check(event)
        name = package["key"]
        partial = within(cache, package["sha256"]+".part")
        _download(package,partial,event,lambda n: notify(name,completed+n,total,"download"))
        notify(name,completed+package["bytes"],total,"verify")
        with tempfile.TemporaryDirectory(dir=cache,prefix="extract-") as work:
            _unpack(home,partial,package,event,Path(work))
        if not save_cache:
            partial.unlink(missing_ok=True)
        completed += package["bytes"]
        notify(name,completed,total,"installed")
    try:
        cache.rmdir()
    except OSError:
        pass
