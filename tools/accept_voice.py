"""Verify a delivered local voice and add it, or replace one named plug-in.

Ordinary users can just copy a .voma into Voices. This utility is for accepting
a tested replacement with a different ID, with a verified rollback copy.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dot import voicepack as vp
from dot.paths import TTS_HOME


def checked_copy(source, folder, digest):
    with tempfile.NamedTemporaryFile(prefix=".pending-", suffix=".part", dir=folder, delete=False) as buf:
        tmp = Path(buf.name)
        try:
            with source.open("rb") as src:
                shutil.copyfileobj(src, buf, 2**20)
        except Exception:
            buf.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if vp.checksum(tmp) != digest:
            raise ValueError("Source or destination changed during copy")
        vp.read(tmp).verify()
        return tmp
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def accept(source, *, key, digest, replace, home=TTS_HOME, backups=ROOT/".work/retired", apply=False):
    source, folder = Path(source), vp.folder(home)
    if source.suffix.lower() != ".voma" or source.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Expected a staged .voma outside the live folder")
    new = vp.read(source)
    if new.key != key or vp.checksum(new.verify()) != digest:
        raise ValueError("Unexpected incoming ID or digest")
    if new.meta["kind"] == "service":
        raise ValueError("An offline speaker cannot be replaced by a cloud service")
    vp.clear()
    current, rejected = vp.scan(home)
    if replace is None:
        target = folder / (key.replace(":", "_") + ".voma")
        if (rejected or key in current or target.exists() or target.is_symlink()
                or not folder.is_dir() or folder.is_symlink()):
            raise ValueError("Missing or conflicting destination for a new speaker")
        result = dict(replaced=None, incoming=key, sha256=digest, applied=apply)
        if not apply:
            return result
        pending = checked_copy(source, folder, digest)
        try:
            # Atomic create without overwrite, even if another importer is running.
            if sys.platform == "win32":
                pending.rename(target)
            else:
                target.hardlink_to(pending)
        finally:
            pending.unlink(missing_ok=True)
            vp.clear()
        installed, rejected = vp.scan(home)
        if (rejected or set(installed) != set(current) | {key}
                or vp.checksum(installed[key].verify()) != digest):
            raise ValueError("Recheck the installed catalog after adding " + key)
        return result
    if rejected or replace not in current or (key != replace and key in current):
        raise ValueError("Missing speaker or a conflict in the live folder")
    old = current[replace]
    if old.meta["kind"] in ("service", "kokoro") or old.path.resolve().parent != folder.resolve():
        raise ValueError("Expected a custom local speaker")
    prior = vp.checksum(old.verify())
    backup = backups / (prior + ".voma")
    target = old.path if key == replace else folder / (key.replace(":", "_") + ".voma")
    if key != replace and target.exists():
        raise FileExistsError(target)
    if not apply:
        return dict(replaced=replace, incoming=key, old_sha256=prior, sha256=digest, applied=False)
    backups.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        saved = checked_copy(old.path, backups, prior)
        try:
            saved.rename(backup)
        finally:
            saved.unlink(missing_ok=True)
    if vp.checksum(vp.read(backup).verify()) != prior:
        raise ValueError("Invalid rollback file")
    pending = checked_copy(source, folder, digest)
    try:
        # Both renames are on the destination volume. Keep at least one
        # usable ID throughout. Never overwrite another newly added voice.
        if vp.checksum(old.verify()) != prior:
            raise ValueError("Installed voice changed during acceptance")
        if key == replace:
            pending.replace(target)
        else:
            pending.rename(target)
            try:
                if vp.checksum(old.verify()) != prior:
                    raise ValueError("Old speaker changed during acceptance")
                old.path.unlink()
            except Exception:
                if target.is_file() and vp.checksum(target) == digest:
                    target.unlink()
                raise
    finally:
        pending.unlink(missing_ok=True)
        vp.clear()
    active = vp.get(home, key)
    if (not active or vp.checksum(active.verify()) != digest
            or key != replace and vp.get(home, replace) is not None):
        raise ValueError("Recheck the installed catalog. Rollback copy " + str(backup))
    return dict(replaced=replace, incoming=key, old_sha256=prior, sha256=digest, applied=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--key", required=True)
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--replace")
    choice.add_argument("--add", action="store_true", help="Only add a previously unused ID and filename")
    p.add_argument("--sha256", required=True)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    if not args.path.resolve().is_relative_to((ROOT/".work").resolve()):
        p.error("Use a reviewed file from the private workspace")
    print(accept(args.path, key=args.key, digest=args.sha256, replace=args.replace, apply=args.apply))
