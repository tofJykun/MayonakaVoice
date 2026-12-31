"""Application-local fonts. Copies are content-addressed and never registered system-wide."""
from __future__ import annotations

import hashlib
from pathlib import Path
import os
import shutil
import tempfile

from PySide6.QtGui import QFont, QFontDatabase

from .paths import DATA

FOLDER = DATA / "Fonts"
TYPES = (".otf",".ttf",".ttc",".otc")
_loaded = {}
_system = None


def windows_family():
    global _system
    if _system:
        return _system
    name = QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()
    if name and name.casefold() not in ("sans serif","sans-serif","arial","ms shell dlg 2"):
        _system=name
        return name
    # Qt's offscreen test platform has no native font database. Read Windows' message font.
    if os.name=="nt":
        import ctypes as c
        from ctypes import wintypes as w
        class LogFont(c.Structure):
            _fields_=[(s,w.LONG) for s in ("height","width","escape","rotation","weight")]+[
                ("flags",c.c_ubyte*8),("face",w.WCHAR*32)]
        class Metrics(c.Structure):
            _fields_=[("size",w.UINT),("widths",c.c_int*5),("caption",LogFont),
                      ("small_size",c.c_int*2),("small",LogFont),("menu_size",c.c_int*2),
                      ("menu",LogFont),("status",LogFont),("message",LogFont),("padding",c.c_int)]
        m=Metrics()
        m.size=c.sizeof(m)
        if c.windll.user32.SystemParametersInfoW(0x29,m.size,c.byref(m),0) and m.message.face:
            name=m.message.face
        else:
            name="Segoe UI"
    _system=name or "Sans Serif"
    return _system


def bootstrap():
    if not QFontDatabase.families():
        root=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
        for name in ("segoeui.ttf","seguisb.ttf","segoeuib.ttf","msyh.ttc","msyhbd.ttc"):
            QFontDatabase.addApplicationFont(str(root/name))
    windows_family()


def _load(path):
    if not path.is_file() or path.suffix.lower() not in TYPES or path.is_symlink() or not 1024<=path.stat().st_size<=160*1024*1024:
        return []
    fingerprint=(path.resolve(),path.stat().st_size,path.stat().st_mtime_ns)
    if fingerprint not in _loaded:
        with path.open("rb") as f:
            if f.read(4) not in (b"OTTO",b"ttcf",b"\0\1\0\0",b"true"):
                return []
        idx=QFontDatabase.addApplicationFont(str(path.absolute()))
        _loaded[fingerprint]=list(QFontDatabase.applicationFontFamilies(idx)) if idx>=0 else []
    return _loaded[fingerprint]


def imported(folder=None):
    folder=folder or FOLDER
    families={}
    for path in sorted(folder.glob("*")):
        try:
            if path.resolve().parent!=folder.resolve():
                continue
            for name in _load(path):
                if len(name)<=100 and name.isprintable():
                    families.setdefault(name,path.name)
        except (OSError,ValueError):
            continue
    return families


def import_font(source,folder=None):
    folder=folder or FOLDER
    source=Path(source)
    if source.suffix.lower() not in TYPES or not source.is_file() or not 1024<=source.stat().st_size<=160*1024*1024:
        raise ValueError("Choose a TTF, OTF, TTC or OTC font up to 160 MB.")
    folder.mkdir(exist_ok=True,parents=True)
    with source.open("rb") as f:
        digest=hashlib.file_digest(f,"sha256").hexdigest()
    filename=digest[:20]+source.suffix.lower()
    dest=folder/filename
    if dest.is_symlink() or dest.resolve().parent!=folder.resolve():
        raise ValueError("Choose a local fonts folder.")
    is_new=not dest.exists()
    if is_new:
        with tempfile.NamedTemporaryFile(dir=folder,delete=False,suffix=".part") as target:
            tmp=Path(target.name)
            try:
                with source.open("rb") as f:
                    shutil.copyfileobj(f,target)
            except Exception:
                target.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            with tmp.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                    raise ValueError("The font changed during import.")
            tmp.rename(dest)
        finally:
            tmp.unlink(missing_ok=True)
    names=_load(dest)
    if not names:
        if is_new:
            dest.unlink(missing_ok=True)
        raise ValueError("The selected font cannot be loaded by Windows or Qt.")
    return names


def face(family=""):
    system=windows_family()
    # Do not inject a user-controlled font name into a stylesheet.
    chosen=family if family and family in imported() else system
    families=list(dict.fromkeys([chosen,system,"Microsoft YaHei UI","Microsoft YaHei","Segoe UI"]))
    font=QFont(families)
    font.setPixelSize(14)
    return font
