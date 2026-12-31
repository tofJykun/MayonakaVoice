"""Generate integrity pins for the optional, user-initiated runtime installer.

Public wheel links and their SHA256 digests are from PyPI, independent of the installed
files. The native voice back ends are fetched by the installer, never bundled as voices.
"""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot import library
from install_models import PACKS, BASE, TTS, sha
import install_piper
import install_languages
import install_runtime


def collected(path, source=None):
    if not path.is_file() or not path.resolve().is_relative_to(TTS.resolve()):
        raise ValueError(path)
    name = path.relative_to(TTS).as_posix()
    return dict(name=name, member=source or name, bytes=path.stat().st_size, sha256=sha(path))


def file_package(key, category="languages"):
    folder, url, size, digest = PACKS[key]
    stamp = json.loads((folder / (key+".json")).read_bytes())
    if stamp["sha256"] != digest or stamp["url"] != BASE+url:
        raise ValueError(f"{key} does not match the pinned upstream package")
    records = []
    for rel, expected in stamp["files"].items():
        name = Path(rel)
        if len(name.parts) != 2 or name.suffix not in (".onnx", ".txt", ".json", ".fst", ".bin") and name.name not in ("LICENSE","MODEL_CARD"):
            continue
        r = collected(folder/name, name.as_posix())
        if r["sha256"] != expected:
            raise ValueError("Unexpected installed file " + rel)
        records.append(r)
    if not any(r["name"].endswith(".onnx") for r in records):
        raise ValueError("No matching language engine")
    return dict(key=key, category=category, url=BASE+url, bytes=size, sha256=digest, extract="bz2",
                files=sorted(records, key=lambda x:x["name"]))


def packages():
    install_piper.setup()
    for key in ["cantonese", "supertonic", "fanchen", "melo"]:
        yield file_package(key)
    for name in library.BASE_SPEAKER.values():
        yield file_package(library.PIPER[name])
    for url, path, digest in install_languages.files():
        if path.parent.name == "laura":
            single = collected(path)
            if single["sha256"] != digest:
                raise ValueError(path)
            yield dict(key="laura-"+path.name, category="languages", url=url, bytes=single["bytes"],
                       sha256=digest, extract="raw", files=[single])
    cuda = install_runtime.GPU
    url, digest = install_runtime.WHEEL.split("#sha256=")
    items = [collected(p, p.relative_to(cuda).as_posix()) for p in (cuda/"sherpa_onnx").rglob("*")
             if p.suffix in (".py", ".dll", ".pyd")]
    yield dict(key="sherpa-onnx-cuda", category="gpu", url=url, bytes=214654572, sha256=digest,
               extract="wheel", files=sorted(items,key=lambda x:x["name"]))
    wheels = json.loads((ROOT / "tools/nvidia-wheels.json").read_bytes())
    for key, (spec, dll) in install_runtime.NVIDIA.items():
        name, version = spec.replace("-","_").split("==")
        info = wheels[key]
        if not info["url"].endswith("/"+name+"-"+version+"-py3-none-win_amd64.whl"):
            raise ValueError(spec)
        folder = cuda / "nvidia" / key
        records = [collected(p,p.relative_to(cuda).as_posix()) for p in sorted((folder/"bin").glob("*.dll"))]
        if not records or not any(r["name"].endswith("/"+dll) for r in records):
            raise ValueError(dll)
        for lic in sorted(folder.glob("*.dist-info/**/LICENSE*")):
            if lic.is_file():
                records.append(collected(lic,lic.relative_to(folder).as_posix()))
        yield dict(key=key, category="gpu", extract="wheel", files=records, **info)


if __name__ == "__main__":
    manifest = list(packages())
    out = ROOT / "assets/component-pins.json"
    out.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    print("Pinned", len(manifest), "packages", sum(p["bytes"] for p in manifest), "bytes")
    for p in manifest:
        print(p["key"],len(p["files"]),p["bytes"])
