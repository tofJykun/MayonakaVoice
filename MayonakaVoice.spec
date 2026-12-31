# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs

root = Path(SPECPATH).resolve()
bins = collect_dynamic_libs("sherpa_onnx")
bins.append((str(root/".work"/"native"/"MayonakaAudio.dll"), "native"))
bins.append((str(root/".work"/"native"/"MayonakaSpeech.dll"), "native"))
a = Analysis([str(root/"main.py")], pathex=[str(root)], binaries=bins,
             datas=[(str(root/"assets"/name),"assets") for name in ("cuda.conf","cpu.conf","asr-compact.conf","component-pins.json","mayonaka.lexicon")],
             hiddenimports=["main", "dot.conversion", "dot.ort", "dot.selftest", "dot.tone", "dot.exercise",
                            "shiboken6", "numpy",
                            "_cffi_backend", "packaging.version", "platform", "sysconfig",
                            "dbm", "importlib.resources", "importlib.metadata", "pickle", "inspect",
                            "contextvars","unicodedata","pkgutil","zlib","gzip","copyreg","binascii",
                            "importlib.util","importlib.abc","importlib.machinery","wave","fractions",
                            "tomllib","argparse","configparser","xml.etree.ElementTree","xml.sax",
                            "tarfile","zipfile","csv","bz2","lzma","difflib","logging.handlers",
                            "codecs","encodings.idna","pathlib","multiprocessing","dataclasses",
                            "json","tempfile","decimal","gettext","typing","html.parser","http.client",
                            # External language modules are outside PyInstaller's import graph.
                            # OpenJTalk imports Pydantic's validators when the first Japanese
                            # cross-language voice is loaded, even in a CPU-only installation.
                            "zoneinfo", "colorsys"],
             hookspath=[], runtime_hooks=[],
             excludes=["tkinter","matplotlib","IPython","pytest","setuptools","PIL","PyQt5","PyQt6",
                       "PySide6.QtNetworkAuth","PySide6.QtOpenGLWidgets","PySide6.QtPdf",
                       "PySide6.QtWebEngineCore","PySide6.QtWebEngineQuick","PySide6.QtWebEngineWidgets",
                       "PySide6.QtQml","PySide6.QtQuick","PySide6.QtWidgets.QUiLoader",
                       "onnxruntime"],
             noarchive=False, optimize=1)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], name="MayonakaVoice", exclude_binaries=True,
          contents_directory="AppRuntime",
          icon=str(root/"assets/Dot.ico"), debug=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False,
          bootloader_ignore_signals=False)
dist = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MayonakaVoice")
