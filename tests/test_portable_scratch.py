"""Retire only our isolated MayonakaVoice first-run and migration copies."""

import os
import stat
from types import SimpleNamespace
from pathlib import Path
import pytest

from tools import check_portable


def test_optional_between_launch_wait(monkeypatch):
    now=[100.]
    monkeypatch.setattr(check_portable.time,"monotonic",lambda:now[0])
    monkeypatch.setattr(check_portable.time,"sleep",lambda seconds:now.__setitem__(0,now[0]+seconds))
    monkeypatch.setattr(check_portable,"available_commit_mib",lambda:3210 if now[0]>=103 else 3100)
    monkeypatch.setattr(check_portable,"available_physical_mib",lambda:1220 if now[0]>=106 else 1100)
    assert check_portable.wait_capacity(0)==0 and now[0]==100
    assert check_portable.wait_capacity(10)==6 and now[0]==106
    assert check_portable.wait_capacity(10)==0
    monkeypatch.setattr(check_portable,"available_commit_mib",lambda:1800)
    with pytest.raises(MemoryError):
        check_portable.wait_capacity(4)
    assert now[0]==110


def test_disposable_profiles_exclude_personal_git_settings_and_catalog_network(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "personal.config")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "https:file")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "1")
    monkeypatch.setenv("GIT_ASKPASS", "personal-helper")
    monkeypatch.setenv("SSH_AUTH_SOCK", "example")
    monkeypatch.setenv("GCM_PROVIDER", "example")
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    isolated = check_portable.isolate(tmp_path / "empty profile")
    assert isolated["GIT_CONFIG_GLOBAL"] == os.devnull
    assert isolated["GIT_CONFIG_NOSYSTEM"] == "1"
    assert isolated["GIT_ALLOW_PROTOCOL"] == "file"
    assert isolated["GIT_TERMINAL_PROMPT"] == "0"
    assert isolated["GCM_INTERACTIVE"] == "never"
    assert not {"GIT_ASKPASS", "SSH_AUTH_SOCK", "GCM_PROVIDER"} & isolated.keys()
    assert os.environ["GIT_CONFIG_GLOBAL"] == "personal.config"
    assert os.environ["GIT_ALLOW_PROTOCOL"] == "https:file"


@pytest.mark.parametrize("initial", [(2799, 1000), (5000, 849)])
def test_migration_guard_checks_host_before_launch(tmp_path, monkeypatch, initial):
    monkeypatch.setattr(check_portable, "available_commit_mib", lambda: initial[0])
    monkeypatch.setattr(check_portable, "available_physical_mib", lambda: initial[1])
    monkeypatch.setattr(check_portable.subprocess, "Popen", lambda *a, **k: pytest.fail("Started an EXE"))
    with pytest.raises(MemoryError, match="new migration check"):
        check_portable.run_isolated(["app"], tmp_path, {})


@pytest.mark.parametrize("remaining", [(1319, 700), (4400, 339)])
def test_migration_guard_stops_its_own_test_only(tmp_path, monkeypatch, remaining):
    commit, physical = iter([4700, remaining[0]]), iter([1700, remaining[1]])
    monkeypatch.setattr(check_portable, "available_commit_mib", lambda: next(commit))
    monkeypatch.setattr(check_portable, "available_physical_mib", lambda: next(physical))
    events = []

    class Child:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            events.append("exit")

        def poll(self):
            return None

        def kill(self):
            events.append("kill")

        def wait(self):
            events.append("wait")

    monkeypatch.setattr(check_portable.subprocess, "Popen", lambda *a, **k: Child())
    with pytest.raises(MemoryError, match="Stopping migration check"):
        check_portable.run_isolated(["app"], tmp_path, {})
    assert events == ["kill", "wait", "exit"]


def test_migration_source_is_pinned_and_reproducible(tmp_path):
    trial = tmp_path / "trial"
    local = tmp_path / "local"
    local.mkdir()
    component = local / "language.onnx"
    component.write_bytes(b"abcd")
    record = dict(name=component.name, bytes=4, sha256=check_portable.vp.checksum(component))
    select = check_portable.component_source
    assert select(trial, local, record) == component
    trial.mkdir()
    candidate = trial / component.name
    candidate.write_bytes(b"dcba")
    assert select(trial, local, record) == component
    candidate.write_bytes(b"abcd")
    assert select(trial, local, record) == candidate
    for path in (candidate, component):
        path.write_bytes(b"abcd!")
    with pytest.raises(FileNotFoundError, match="check_components"):
        select(trial, local, record)
    with pytest.raises(ValueError, match="Bad installation path"):
        select(trial, local, {**record, "name": "../other"})


def test_removal_never_changes_a_hard_link_target(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(check_portable, "WORK", work)
    original = tmp_path / "stage.exe"
    original.write_bytes(b"keep")
    chosen = work / "mv-test-simulation"
    chosen.mkdir()
    link = chosen / "fresh.exe"
    link.hardlink_to(original)
    user = chosen / "New user" / "CodexHome" / ".tmp" / ".git" / "objects" / "pack"
    user.mkdir(parents=True)
    pack = user / "temporary.idx"
    pack.write_bytes(b"readonly")
    pack.chmod(stat.S_IREAD)
    check_portable.cleanup_test_folder(chosen)
    assert not chosen.exists() and original.read_bytes() == b"keep"
    check_portable.cleanup_test_folder(chosen)


def test_unexpected_paths_are_rejected(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(check_portable, "WORK", work)
    for path in [
        work,
        tmp_path / "mv-first-wrong",
        work / "retired",
        work / "unrelated" / "mv-first-left",
    ]:
        path.mkdir(parents=True, exist_ok=True)
        with pytest.raises(ValueError):
            check_portable.cleanup_test_folder(path)
        assert path.is_dir()


def test_link_does_not_redirect_cleanup(tmp_path, monkeypatch):
    work = tmp_path / "work"
    chosen = work / "mv-first-links"
    chosen.mkdir(parents=True)
    monkeypatch.setattr(check_portable, "WORK", work)
    target = tmp_path / "outside"
    target.mkdir()
    jump = chosen / "jump"
    try:
        jump.symlink_to(target, target_is_directory=True)
    except (NotImplementedError, OSError):
        # A standard Windows user may lack permission to make a real link.
        # Simulate reparse metadata on the empty directory in that case.
        jump.mkdir()
        original = Path.lstat

        def metadata(item):
            if item.name == "jump":
                return SimpleNamespace(
                    st_mode=stat.S_IFDIR,
                    st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                )
            return original(item)

        monkeypatch.setattr(Path, "lstat", metadata)
    with pytest.raises(ValueError):
        check_portable.cleanup_test_folder(chosen)
    assert target.is_dir() and chosen.is_dir()


def test_desktop_lock_is_limited_to_known_log_and_empty_working_directory(tmp_path):
    base = tmp_path / "mv-first-locked"
    app = base / "新用户 路径/MayonakaVoice"
    app.mkdir(parents=True)
    log = base / "PrivateProfile/AppData/LocalLow/SogouPY/LOG/APP/SGTool_12.log"
    log.parent.mkdir(parents=True)
    log.write_text("test")
    pending = set()
    handler = check_portable._desktop_lock_handler(base, pending)

    def blocked(operation, path, winerror=32):
        exc = PermissionError("locked")
        exc.winerror = winerror
        handler(operation, str(path), (PermissionError, exc, None))

    blocked(os.rmdir, app)
    blocked(os.unlink, log)
    blocked(os.rmdir, log.parent, 145)
    helper = base / "PrivateProfile/AppData/LocalLow/SogouPY/logs/SGTool/123/log.txt"
    mapped = base / "PrivateProfile/AppData/LocalLow/SogouPY/mmkv/engine_0"
    blocked(os.unlink, helper)
    blocked(os.unlink, mapped)
    blocked(os.rmdir, base, 145)
    assert pending == {app, log, helper, mapped}
    for bad in (base / log.name, log.with_name("another.log"), tmp_path / "SGTool_0.log"):
        with pytest.raises(PermissionError):
            blocked(os.unlink, bad)
    with pytest.raises(PermissionError):
        blocked(os.unlink, log, 5)
    with pytest.raises(PermissionError):
        blocked(os.unlink, helper.parent.parent / "unrelated/log.txt")
    (app / "unexpected.txt").write_text("extra")
    with pytest.raises(PermissionError):
        blocked(os.rmdir, app)
    (base / "extra.txt").write_text("unknown")
    with pytest.raises(PermissionError):
        blocked(os.rmdir, base, 145)


def test_deferred_cleanup_refuses_migration_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(check_portable, "WORK", tmp_path)
    chosen = tmp_path / "mv-test-not-desktop"
    chosen.mkdir()
    with pytest.raises(ValueError):
        check_portable.cleanup_desktop_profile(chosen)
    assert chosen.is_dir()
