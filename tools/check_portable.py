"""Run a staged build with the stock two voices, an empty Codex profile and no installed Python dependencies."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
import json
import os
import shutil
import stat
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dot import components,voicepack as vp
from dot.runtime import available_commit_mib, available_physical_mib
from tools.release import STAGE,VOICES,T,TTS,WORK


def _desktop_lock_handler(base, deferred):
    """Only defer locked test IME files or an empty application working directory."""
    app = base / "MayonakaVoice"
    portable = base / "新用户 路径/MayonakaVoice"
    ime = base / "PrivateProfile/AppData/LocalLow/SogouPY"

    def handle(operation, name, info):
        exc = info[1]
        path = Path(str(name).removeprefix("\\\\?\\"))
        code = getattr(exc, "winerror", None)
        if code == 32 and operation is os.unlink and path.is_relative_to(ime):
            rel = path.relative_to(ime)
            known_log = (rel.parent == Path("LOG/APP") and rel.match("SGTool_*.log"))
            helper_log = (len(rel.parts) == 4 and rel.parent.parent == Path("logs/SGTool")
                          and rel.parent.name.isdecimal() and rel.name == "log.txt")
            mapped = rel in (Path("mmkv/engine_0"), Path("mmkv/engine_0.crc"))
            if known_log or helper_log or mapped:
                deferred.add(path)
                return
        if operation is os.rmdir and code == 32 and path in (app, portable) and not any(path.iterdir()):
            deferred.add(path)
            return
        if operation is os.rmdir and code == 145 and any(path in p.parents for p in deferred):
            # A parent may survive only because of the known locked descendants.
            if all(any(p == child or child in p.parents for p in deferred) for child in path.iterdir()):
                return
        raise exc

    return handle


def cleanup_test_folder(folder, *, desktop=False):
    """Remove only an isolated test copy, including long Codex plugin paths on Windows."""
    original = Path(folder).absolute()
    root = WORK.resolve()
    if original.parent != root or not original.name.startswith(("mv-test-", "mv-first-")):
        raise ValueError("Unexpected temporary test folder")
    if not original.exists():
        return
    if original.resolve() != original:
        raise ValueError("Test path was redirected")
    if desktop and not original.name.startswith("mv-first-"):
        raise ValueError("Not a desktop test")
    # All checks before removal. A test copy can have NTFS hard links to stock
    # files, so unlink its entries only and never change a shared file.
    path = original
    if os.name == "nt" and original.drive and not original.drive.startswith("\\"):
        path = Path("\\\\?\\" + str(original))
    for attempt in range(10):
        try:
            pending = [path]
            readonly = []
            while pending:
                current = pending.pop()
                info = current.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Unexpected link in temporary test folder")
                if stat.S_ISDIR(info.st_mode):
                    pending.extend(current.iterdir())
                elif (os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
                      and info.st_nlink == 1 and current.relative_to(path).parts[0] in ("PrivateProfile", "New user")
                      and ".git" in current.parts):
                    # Git marks its own temporary pack files read-only.
                    readonly.append(current)
            for item in readonly:
                check = item.lstat()
                if stat.S_ISREG(check.st_mode) and check.st_nlink == 1 and not check.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    item.chmod(stat.S_IREAD | stat.S_IWRITE)
            deferred = set()
            shutil.rmtree(path, onerror=_desktop_lock_handler(original, deferred) if desktop else None)
            if deferred and original.exists():
                with (original/".pending-test-cleanup").open("x", encoding="ascii") as marker:
                    marker.write("Temporary desktop test")
                print("Deferred locked test entries:", original.name, len(deferred), flush=True)
            return
        except OSError as exc:
            if not original.exists():
                return
            if attempt == 9:
                raise OSError(f"Could not release test copy {original.name}") from exc
            time.sleep(1 + attempt * .5)


def cleanup_desktop_profile(base):
    """IME processes may hold test-only logs beyond the lifetime of a Windows GUI."""
    cleanup_test_folder(base, desktop=True)


def check_test_space(base, additional=0):
    # Guard development tools only. Never simulate exhaustion on the host.
    if shutil.disk_usage(base).free < 512*1024**2 + additional:
        raise OSError("Insufficient scratch space for an isolated test. Free at least 512 MiB plus the plugin size.")


def linked(source,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        if vp.checksum(dest)!=vp.checksum(source):
            raise FileExistsError(dest)
        return
    try:
        dest.hardlink_to(source)
    except OSError:
        shutil.copyfile(source,dest)


def component_source(trial,local,record):
    """Use one complete, pinned file. Never borrow an unchecked installation."""
    for directory in (trial,local):
        src=components.within(directory,record["name"])
        if components.matches(src,record,hashes=True):
            return src
    raise FileNotFoundError(f"Missing or changed component {record['name']}. "
                            "Run tools/check_components.py --install-test first.")


def simulate(root,full,gpu):
    check_test_space(WORK)
    inventory=json.loads((STAGE/"portable.json").read_bytes())
    for name in [*inventory["files"],"portable.json"]:
        src=STAGE/name
        dst=root/name
        linked(src,dst)
    if full:
        base=WORK/"component-trial"/T
        copied={"trial":0,"local":0,"stock":0}
        for p in components.catalog():
            if p["category"]=="gpu" and not gpu:
                continue
            for record in p["files"]:
                target=components.within(root/T,record["name"])
                if target.exists():
                    copied["stock"]+=1
                    continue
                source=component_source(base,TTS,record)
                linked(source,target)
                copied["trial" if source.is_relative_to(base) else "local"]+=1
        print("Verified optional files by source:",copied,flush=True)
        if components.missing(root/T,["languages"]+(["gpu"] if gpu else []),hashes=True):
            raise ValueError("Incomplete new installation")
    if set(vp.scan(root/T)[0])!=set(VOICES):
        raise ValueError("A personal voice was copied into the release")
    return copied if full else {}


def isolate(home):
    env={k:v for k,v in os.environ.items() if not k.startswith(
         ("PYTHON","CODEX_","OPENAI_","DOT_","MAYONAKA_","VIRTUAL_ENV","CONDA_","NODE_","QT_","_PYI_",
          "GIT_","GCM_","SSH_"))}
    for path in (home/"CodexHome",home/"Temp",home/"AppData/Roaming",home/"AppData/Local"):
        path.mkdir(parents=True,exist_ok=True)
    env.update(CODEX_HOME=str(home/"CodexHome"),USERPROFILE=str(home),HOME=str(home),
               APPDATA=str(home/"AppData/Roaming"),LOCALAPPDATA=str(home/"AppData/Local"),
               TEMP=str(home/"Temp"),TMP=str(home/"Temp"),QT_QPA_PLATFORM="offscreen",
               PYTHONDONTWRITEBYTECODE="1")
    # The signed-out client may try to refresh the optional plugin catalog.
    # A background git fetch can keep an isolated profile open long after the
    # window closes. These settings apply only to disposable local tests.
    env.update(GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    env["PATH"]=os.pathsep.join(str(Path(env["SYSTEMROOT"])/p) for p in ("System32",".","System32/Wbem"))
    return env


def run_isolated(argv, root, env, *, timeout=320):
    """Keep the test from exhausting the host. Watch only the child we create."""
    deadline = time.monotonic() + timeout
    floor = {"commit_mib": available_commit_mib(), "physical_mib": available_physical_mib()}
    if floor["commit_mib"] < 2800 or floor["physical_mib"] < 850:
        raise MemoryError(f"Too little memory for a new migration check: {floor}")
    with subprocess.Popen(argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        try:
            while proc.poll() is None:
                floor["commit_mib"] = min(floor["commit_mib"], available_commit_mib())
                floor["physical_mib"] = min(floor["physical_mib"], available_physical_mib())
                if floor["commit_mib"] < 1320 or floor["physical_mib"] < 340:
                    raise MemoryError(f"Stopping migration check to leave memory for other apps: {floor}")
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(argv, timeout)
                time.sleep(0.2)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        return proc.returncode, floor


def wait_capacity(seconds):
    """A test can wait between isolated child processes, never inside a timed run."""
    if not seconds:
        return 0.
    started=time.monotonic()
    while available_commit_mib()<3200 or available_physical_mib()<1210:
        remaining=seconds-(time.monotonic()-started)
        if remaining<=0:
            raise MemoryError("No spare memory for another isolated launch")
        time.sleep(min(3,remaining))
    return round(time.monotonic()-started,2)


def test(root,env,voice,options,wait_memory=0):
    check_test_space(root)
    idle=wait_capacity(wait_memory)
    log=root/"reports"/("selftest-"+voice.replace(":","-")+".json")
    t0=time.monotonic()
    exe=root/"MayonakaVoice.exe"
    print("Checking",voice,*options,"commit MiB",available_commit_mib(),flush=True)
    code,floor=run_isolated([str(exe),"--check","--voice",voice,"--portable",*options],root,env)
    r=json.loads(log.read_bytes()) if log.exists() else {}
    if code or not r.get("ok") or r.get("audio_backend")!="virtual" or r.get("portaudio_imported",True):
        print("Last recorded step:",{k:v for k,v in r.items() if k not in ("engine","error")},flush=True)
        crash=log.with_name("portable-trace.txt")
        if crash.is_file():
            print(crash.read_text(encoding="utf-8",errors="replace")[-1500:],flush=True)
        raise RuntimeError(f"{voice} failed ({code}): "+str(r.get("error"))[-1040:])
    if r.get("adaptive_memory") is not ("--adaptive-memory" in options):
        raise ValueError("Unexpected memory policy in portable build")
    if any(root.rglob(".mv-weights-*.onnx")):
        raise ValueError("Temporary model index retained in the test installation")
    r["min_host_memory"]=floor
    r["wait_before_launch_s"]=idle
    if "--codex" in options:
        if r["signed_in"] or r["session_list_count"] or r["codex_exe"]!="Runtime/Codex/bin/codex.exe":
            raise ValueError("Test did not use an isolated Codex account")
    if not r["standalone"] or r["installed_voice_count"]!=len(vp.scan(root/T)[0]):
        raise ValueError("App read an unexpected voice library")
    r.pop("engine",None)
    r["wall_time"]=round(time.monotonic()-t0,1)
    print("OK",voice,r["round_trip"],r["wall_time"],"s",flush=True)
    return r


def run(args,base):
    root=base/("Application" if args.ascii else "中文 目录")/"MayonakaVoice"
    env=isolate(base/"New user")
    if not args.gpu:
        env["DOT_CPU"]="1"
    component_sources=simulate(root,args.full,args.gpu)
    sha=vp.checksum(root/"MayonakaVoice.exe")
    if sha!=vp.checksum(ROOT/"MayonakaVoice.exe"):
        raise ValueError("Run tools/release.py --stage again before testing this build")
    memory_options=["--adaptive-memory"] if args.adaptive_memory else []
    report=dict(exe_sha256=sha,exact_stage=sha==vp.checksum(STAGE/"MayonakaVoice.exe"),
                adaptive_memory=args.adaptive_memory,
                manifest_sha256=vp.checksum(root/"portable.json"),supplied=list(VOICES),
                full=args.full,gpu=args.gpu,non_ascii_path=not str(root).isascii(),
                component_sources=component_sources,
                results=[],ok=False)
    report_path=ROOT/"reports"/("portable-"+args.label+".json")
    report_path.parent.mkdir(exist_ok=True)
    write=lambda: report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    write()
    if not args.skip_stock:
        options=["--gui","--codex","--speaker",*memory_options]
        r=test(root,env,VOICES[0],options,args.wait_memory)
        if r["loaded_rows"]!=2 or bool(r["missing_languages"])==args.full:
            raise ValueError("Stock profile or language detection mismatch")
        if args.gpu and not r["cuda"] and not r["memory_limited"] and not r["cpu_fallback"]:
            raise ValueError("Installed GPU plugin was not active and no resource limit was recorded")
        report["results"].append(r)
        write()
    trial=vp.folder(root/T)
    for k in args.plugins:
        src=vp.get(TTS,k)
        if not src or k in VOICES or src.meta["kind"]=="service":
            raise ValueError(k)
        path=trial/("copied "+src.path.name)
        check_test_space(base, src.path.stat().st_size)
        try:
            shutil.copyfile(src.verify(),path)
            vp.clear()
            if set(vp.scan(root/T)[0])!=set(VOICES)|{k}:
                raise ValueError("Voice copy failed")
            options=["--cross"] if args.cross else []
            r=test(root,env,k,options+memory_options,args.wait_memory)
            report["results"].append(r)
        finally:
            path.unlink(missing_ok=True)
            vp.clear()
        if set(vp.scan(root/T)[0])!=set(VOICES):
            raise ValueError("Removed voice still visible")
        write()
    report["ok"]=True
    write()
    print("Finished",report_path,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full",action="store_true")
    parser.add_argument("--ascii",action="store_true")
    parser.add_argument("--gpu",action="store_true")
    parser.add_argument("--adaptive-memory",action="store_true",help="Opt into memory-aware speech loading")
    parser.add_argument("--cross",action="store_true")
    parser.add_argument("--skip-stock",action="store_true")
    parser.add_argument("--plugins",nargs="*",default=[])
    parser.add_argument("--label",default="two-voices")
    parser.add_argument("--wait-memory",type=int,default=0,
                        help="Maximum seconds to wait before each new process when the host is busy")
    args=parser.parse_args()
    if not 0<=args.wait_memory<=3600:
        parser.error("--wait-memory must be between 0 and 3600 seconds")
    if not args.label.replace("-","").isalnum() or args.gpu and not args.full:
        parser.error("Use a short label. GPU check requires --full.")
    tmp=Path(tempfile.mkdtemp(prefix="mv-test-",dir=WORK))
    try:
        run(args,tmp)
    finally:
        cleanup_test_folder(tmp)
