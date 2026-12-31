"""Resolve the same runtime layout for a portable copy, a local install and development."""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import json
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CONFIG = DATA / "installation.json"
APP = "MayonakaVoice"


@dataclass(frozen=True)
class Installation:
    asr: str = ""
    tts: str = ""
    codex: str = ""
    workspace: str = ""

    @classmethod
    def read(cls, path=CONFIG):
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
            return cls(**{k: doc[k] for k in cls.__dataclass_fields__
                          if isinstance(doc.get(k), str) and "\0" not in doc[k]})
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, path=CONFIG):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)


def absolute(value, root=ROOT):
    path = Path(os.path.expandvars(str(value).strip().strip('"'))).expanduser()
    return (path if path.is_absolute() else root / path).resolve()


def portable_path(path, root=ROOT):
    path = absolute(path, root)
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def fst_path(path):
    """Kaldi FST uses a narrow filename API on Windows. Prefer an ASCII relative path."""
    path=Path(path)
    value=str(path)
    if (os.name!="nt" or value.isascii()) and "," not in value:
        return value
    try:
        relative=os.path.relpath(path)
        if relative.isascii() and "," not in relative and not relative.startswith("-"):
            return relative
    except ValueError:
        pass
    if os.name=="nt":
        import ctypes as c
        buffer=c.create_unicode_buffer(32768)
        n=c.windll.kernel32.GetShortPathNameW(str(path),buffer,len(buffer))
        if 0<n<len(buffer) and buffer.value.isascii() and "," not in buffer.value:
            return buffer.value
    # A custom folder can be on another volume with 8.3 names disabled.
    # Keep a small ASCII-named copy beneath the writable application directory.
    from .voicepack import checksum
    rel=Path("data/runtime/fst")/(checksum(path)+".fst")
    if Path.cwd().resolve()==ROOT.resolve():
        import tempfile, shutil
        dest=ROOT/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.is_file() or checksum(dest)!=dest.stem:
            with tempfile.NamedTemporaryFile(dir=dest.parent,suffix=".part",delete=False) as f:
                temp=Path(f.name)
            try:
                shutil.copyfile(path,temp)
                temp.replace(dest)
            finally:
                temp.unlink(missing_ok=True)
        return str(rel)
    return value


def model_home(kind, settings, root=ROOT, env=None):
    env = os.environ if env is None else env
    value = (env.get("MAYONAKA_" + kind.upper() + "_HOME") or
             env.get("DOT_" + kind.upper() + "_HOME") or getattr(settings, kind))
    if value:
        return absolute(value, root)
    name = "SherpaONNX-" + kind.upper()
    local = root / "Runtime" / name
    if local.is_dir() or (root / "portable.json").is_file():
        return local
    return Path("D:/") / name


def codex_candidates(settings=None, root=ROOT, env=None):
    """Windows native binary only, without running scripts or looking for tools in the project cwd."""
    env = os.environ if env is None else env
    settings = settings if settings is not None else Installation.read()
    override = env.get("MAYONAKA_CODEX") or settings.codex
    if override:
        path = absolute(override, root)
        yield path / "codex.exe" if path.is_dir() else path
        return
    home = Path(env.get("CODEX_HOME", str(Path.home() / ".codex")))
    yield home / "packages/app-server-daemon/current/bin/codex.exe"
    yield root / "Runtime/Codex/bin/codex.exe"
    yield root / "Runtime/Codex/codex.exe"
    yield Path.home() / ".local/bin/codex.exe"
    appdata = env.get("APPDATA")
    if appdata:
        npm = Path(appdata) / "npm"
        native = "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc"
        for sub in ("bin/codex.exe", "codex/codex.exe"):
            yield npm / native / sub
    for folder in env.get("PATH", "").split(os.pathsep):
        base = Path(folder.strip('"'))
        if base.is_absolute() and base != Path.cwd():
            yield base / "codex.exe"


def find_codex(settings=None, root=ROOT, env=None):
    return next((path for path in codex_candidates(settings, root, env)
                 if path.suffix.lower() == ".exe" and path.is_file()), None)


INSTALL = Installation.read()
TTS_HOME = model_home("tts", INSTALL)
ASR_HOME = model_home("asr", INSTALL)
WORKSPACE = absolute(INSTALL.workspace) if INSTALL.workspace else ROOT
