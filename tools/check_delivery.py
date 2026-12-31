"""Read-only integration checks for the two editions, including the actual archive.

Writes reports/summary.json. A functional failure and a performance overrun are
different findings. Both return nonzero status, and timings are kept for review.
No device, account or network calls.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.evidence import runtime_id, save
from tools.release import STAGE, DIST, VOICES, safe_name, T
from tools.make_waveforms import index
from tools.make_voice_index import build as voice_index
from dot import voicepack
from dot.paths import TTS_HOME

REPORTS = ROOT / "reports"
DESKTOP = {"kokoro:3","kokoro:92","rvc:tianyi","rvc:miku","rvc:miku_soft","rvc:teto",
           "rvc:mambo","bvp:kobe","gsv:yuezheng_ling","melo:0"}


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(key):
    return json.loads((REPORTS/(key+".json")).read_text(encoding="utf-8-sig"))


def norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def stats(values, target=1500):
    x = sorted(values)
    require(x and all(0 < v < 900000 for v in x), "Invalid or missing latency")
    def quantile(f):
        p = (len(x)-1)*f
        i = int(p)
        return round(x[i]+(p-i)*(x[min(i+1,len(x)-1)]-x[i]), 1)
    return dict(count=len(x), target_ms=target, within=sum(v<=target for v in x),
                minimum_ms=x[0], median_ms=quantile(.5), p95_ms=quantile(.95), maximum_ms=x[-1])


def audio_times(rows, key):
    result = stats([r[key] for r in rows])
    result.update(underruns=sum(r["output_underruns"] for r in rows),
                  worst_gap_ms=max(r["max_queue_gap_ms"] for r in rows))
    return result


def links():
    total=0
    for path in [ROOT/"README.md", ROOT/"NOTICE.md", ROOT/"samples/README.md", ROOT/"Start.html",
                 ROOT/"Compare.html", REPORTS/"Timing.html", REPORTS/"VALIDATION.md", *(ROOT/"docs").glob("*.md")]:
        pattern = r'\b(?:href|src)="([^"]+)"' if path.suffix == ".html" else r'\]\(([^)]+)\)'
        for url in re.findall(pattern, path.read_text(encoding="utf-8")):
            if url.startswith(("#","http://","https://","data:","mailto:")):
                continue
            target = (path.parent / unquote(url.split("#")[0])).resolve()
            require(target.is_relative_to(ROOT) and target.is_file(), f"{path.name} -> {url}")
            total+=1
    return total


def first_run(row, sha, manifest_sha):
    """Keep normal Windows launch separate from the instrumented self-tests."""
    require(row.get("exe_sha256") == sha and row.get("manifest_sha256") == manifest_sha,
            "Stale first-run test")
    require(row.get("cli_flags") == [] and row.get("exit_code") == 0
            and row.get("fast_default") is False and row.get("qt_from_app_runtime") is True
            and row.get("no_extraction_directory") is True and row.get("processes") == 1
            and row.get("adaptive_memory_default") is False and row.get("reserve_gpu_default") is False
            and row.get("phrase_flow_default") is False
            and type(row.get("app_wait_seconds_default")) is int and row["app_wait_seconds_default"] == 0
            and type(row.get("silence_ms_default")) is int and row["silence_ms_default"] == 0
            and row.get("wake_match_default") == "phonetic" and row.get("proactive_default") is True
            and row.get("system_font_default") is True
            and all(row.get(key) is True for key in ("fresh_profile", "launch", "setup",
                                                     "normal_exit", "saved_settings", "empty_thread")),
            "First-run profile, windows or shutdown")
    samples = row.get("idle_samples", [])
    require(len(samples) >= 2 and samples[-1][0] > samples[0][0] > 0
            and all(sample["count"] == 1 and sample["private_mib"] > 0 for _, sample in samples),
            "Missing idle measurements")
    return {key: row[key] for key in ("app_ms", "setup_ms", "total_ms", "idle_cpu_system_percent",
                                      "idle_private_mib", "idle_rss_mib")}


def check_archive(sha):
    manifest=STAGE/"portable.json"
    m=json.loads(manifest.read_bytes())
    table=m["files"]
    require(tuple(m["voices"])==VOICES and m["app"]=="MayonakaVoice", "Edition or stock list changed")
    actual={f.relative_to(STAGE).as_posix() for f in STAGE.rglob("*") if f.is_file()}
    require(set(table)|{"portable.json"}==actual, "Stage file list")
    expected={(T/"Voices"/(k.replace(":","_")+".voma")).as_posix() for k in VOICES}
    require(expected=={f for f in actual if f.lower().endswith(".voma")}, "Unexpected voice in archive")
    require(digest(STAGE/"MayonakaVoice.exe")==sha, "Local and portable programs differ")
    for k,s in table.items():
        f=STAGE/k
        require(safe_name(k)==k and not f.is_symlink() and f.resolve().is_relative_to(STAGE.resolve()), k)
        require(f.stat().st_size==s["bytes"] and digest(f)==s["sha256"], "Staged "+k)
        if k.startswith("Source/"):
            require(digest(ROOT/k[7:])==s["sha256"], "Stale source "+k)
    for p in (ROOT/"dot").glob("*.py"):
        require("Source/dot/"+p.name in table, "Missing source file "+p.name)
    archive_sha=digest(DIST)
    require(DIST.with_suffix(".zip.sha256").read_text("ascii").split()==[archive_sha,DIST.name],
            "ZIP digest or filename")
    with ZipFile(DIST) as z:
        require(Counter(z.namelist()) == Counter("MayonakaVoice/"+k for k in actual), "ZIP members")
        require(z.read("MayonakaVoice/portable.json")==manifest.read_bytes(), "ZIP manifest")
        for k,s in table.items():
            with z.open("MayonakaVoice/"+k) as f:
                require(hashlib.file_digest(f,"sha256").hexdigest()==s["sha256"],"Archive member "+k)
    stock=load("installed-portable")
    require(stock["ok"] and stock["file_count"]==2 and set(stock["offline"])==set(VOICES), "Stock voices")
    manifest_sha=digest(manifest)
    normal=first_run(load("first-run"), sha, manifest_sha)
    return dict(zip_sha256=archive_sha,zip_bytes=DIST.stat().st_size,members=len(actual),
                manifest_sha256=manifest_sha,stock=list(VOICES),first_run=normal)


def release(sha):
    verified=check_archive(sha)
    manifest_sha=verified["manifest_sha256"]
    variants={}
    for key in ("stock","full","extended"):
        sim=load("portable-"+key)
        require(sim["ok"] and sim["exact_stage"] and sim["non_ascii_path"] and sim["exe_sha256"]==sha
                and sim["manifest_sha256"]==manifest_sha and tuple(sim["supplied"])==VOICES
                and sim["full"]==(key!="stock"), "Portable "+key)
        rows=sim["results"]
        first=rows[0]
        require(first["loaded_rows"]==2 and set(first["stock"])==set(VOICES) and not first["signed_in"]
                and first["session_list_count"]==0 and not first["attached_user_thread"], "Empty profile")
        require(all(virtual(r) and r["standalone"] and not r["invalid_voice_count"] for r in rows),
                "Portable runtime paths")
        added={r["voice"] for r in rows[1:]}
        require(len(added)==len(rows)-1 and all(r["installed_voice_count"]==3 and
                set(r.get("polyglot",{}))=={"zh","en","ja","ko"} and
                all(info[2] > 0 for info in r["polyglot"].values()) for r in rows[1:]),
                "Portable plugin count or multilingual generation "+key)
        if key=="extended":
            require(not first["missing_languages"] and {"gsv:cinderella_cn","gsv:worldfood_cn","rvc:miku"}<=added,
                    "Extended narrator coverage")
        if key=="full":
            require(not first["missing_languages"] and {"rvc","niao","piper","bvp","gsv","sovits"} <=
                    {v.split(":")[0] for v in added}, "Optional plug-in coverage")
        variants[key]={"copied_then_removed":sorted(added),"cuda":first["cuda"],
                       "memory_limited":first["memory_limited"],"missing_components":first["missing_languages"]}
    families={v.split(":")[0] for row in variants.values() for v in row["copied_then_removed"]}
    require(families==set(load("installed")["families"]), "Missing an offline voice family in migration test")
    return dict(**verified,tests=variants)


def virtual(r):
    return r["packaged"] and r["ok"] and r["audio_backend"]=="virtual" and not r["portaudio_imported"]


def desktop(sha):
    start,auto,cpu,ui=(load(k) for k in ("startup","packaged-gpu","packaged-cpu","ui-summary"))
    require(all(r["executable_sha256"].lower()==sha for r in (start,auto,cpu,ui)), "Stale EXE test")
    require(all(virtual(r) for r in (start,auto,cpu)), "Real device or failed check")
    require(start["connected"] and start["talk_enabled"] and start["english"] and start["chinese"]
            and start["idle"] and not start["speaker_open"], "Startup")
    require(auto["signed_in"] and not auto["attached_user_thread"] and auto["input_blocks"]
            and not auto["output_underruns"] and all(auto["languages"][k][0]==k for k in ("ja","ko","yue")),
            "Automatic backend")
    require(auto["speaker_match"] and cpu["speaker_match"] and not cpu["cuda"]
            and (auto["cuda"] or auto["memory_limited"] or auto["cpu_fallback"]), "Compute backend")
    rows=ui["rows"]
    require(Counter(r["voice"] for r in rows)==Counter(DESKTOP), "Executable coverage")
    for r in rows:
        require(virtual(r) and r["exit_code"]==int(not r["timing_pass"]) and
                r["chars_in"]==r["chars_out"]==30 and all(r[k] for k in
                ("bilingual_asr","bilingual_gui","manual_review","microphone_cancel","synthetic_speaker_filter",
                 "hands_free_resume","hands_free_one_stream","released_before_next_input","released_on_cancel")),
                "Interface "+r["voice"])
    return dict(audio_times(rows,"end_to_start_ms"),startup_ms=start["process_ms"],transport=start["codex"],
                cuda=auto["cuda"],memory_limited=auto["memory_limited"],
                times_ms={r["voice"]:r["end_to_start_ms"] for r in rows},
                peak_private_mib=max(r["max_sampled_private_mib"] for r in rows))


def catalog(build):
    from tools.evidence import voice_id
    installed=load("installed")
    sounds=load("catalog")
    require(installed["ok"] and sounds["runtime_id"]==build, "Current installation or render tests")
    packs,errors=voicepack.scan(TTS_HOME)
    current={k:voice_id(p) for k,p in packs.items() if p.meta["kind"]!="service"}
    require(not errors and len(packs)==installed["file_count"] and current==installed["offline"],
            "Voice library changed after verification")
    require((ROOT/"docs/VOICES.md").read_text(encoding="utf-8")==voice_index(),
            "Refresh the local voice file index")
    rows=sounds["rows"]
    require(len(current)==len(rows)==installed["voice_count"] and len(current)>=20
            and {r["voice"]:r["voice_id"] for r in rows}==current and all(r["ok"] for r in rows), "Voice synthesis")
    require(DESKTOP<=current.keys() and {"gsv:cinderella_cn","gsv:worldfood_cn"}<=current.keys() and not
            {"profile:vs_tianyi","profile:vs_ling","openvoice:kobe","profile:cinderella_cn","profile:worldfood_cn"}&current.keys(),
            "Personal voice substitutions")
    received=load("narrator-acceptance")
    require(len(received)==2 and all(row["applied"] and row["quality"]=="近似 / 待验证" and
            digest(packs[row["incoming"]].path)==row["sha256"] and
            digest(ROOT/".work/retired"/(row["old_sha256"]+".voma"))==row["old_sha256"]
            for row in received), "Voice handoff or rollback copy")
    evidence=load("voice-evidence")
    require(all(r["key"] in current and r["file_sha256"]==digest(packs[r["key"]].path)
                for r in evidence["voices"]), "Outdated evidence")
    return dict(files=len(packs),offline=len(current),online=len(packs)-len(current),
                families=installed["families"],awaiting_independent_evaluation=len(evidence["voices"]))


def samples(build):
    rows=index()
    js=(ROOT/"assets/samples.js").read_text(encoding="utf-8")
    require(json.loads(js.split(" = ",1)[1].strip().removesuffix(";"))==rows, "Rebuild waveform data")
    tested=load("installed")["offline"]
    verified=load("voices")
    require(len(verified)==48 and all(tested[r["voice"]]==r["voice_id"] and
            r["runtime_id"]==build and Path(r["file"]).name == r["file"]
            and r["wav_sha256"] == digest(ROOT/"samples"/r["file"]) for r in verified),
            "Outdated voice previews")
    previews={s["file"]:digest(ROOT/s["file"]) for s in rows}
    require(len(set(previews.values()))==len(rows) and
            {p.name for p in (ROOT/"samples").glob("*.wav")}=={Path(k).name for k in previews},
            "Duplicate, missing or orphaned preview")
    layouts=load("sample-layout")
    require(len(layouts)>=4 and all(r["pass"] for r in layouts), "Preview page layout")
    compare = load("compare-layout")
    require(compare["html_sha256"]==digest(ROOT/"Compare.html") and len(compare["rows"])==4 and
            all(r["pass"] and r["files"]==36 for r in compare["rows"]), "Private A/B listening panel")
    return dict(count=len(rows),layouts=len(layouts),comparison_clips=36,files=previews)


def responses(build):
    result={}
    clips=None
    reference={}
    for mode in ("work","casual","game"):
        replay=load("paced-game" if mode=="game" else "paced-final-"+mode)
        rows=replay["rows"]
        require(replay.get("input_sha256") and (clips is None or replay["input_sha256"]==clips),
                "Work, casual and game replay must use the same recordings")
        clips=replay["input_sha256"]
        require(replay["completed"] and replay["runtime_id"]==build and replay["casual"]==(mode=="casual")
                and bool(replay.get("reserve_gpu"))==(mode=="game")
                and len(rows)==12 and {r["case"] for r in rows}==set(range(12)) and all(
                r["voice"]=="kokoro:3" and r["heard"] and r["output_closed"] and not r["portaudio_imported"]
                and r["output_host"]=="Virtual" and r["timing"]["mic"] and 0<len(r["input"])<=30
                and 0<len(r["answer"])<=30 for r in rows), "Paced replay "+mode)
        result[mode]=dict(audio_times(rows,"local_ms"),endpoint_ms=replay["endpoint_ms"],
                          exact=sum(norm(r["input"])==norm(r["heard"]) for r in rows),
                          peak_private_mib=max(r["private_mib"] for r in rows))
        if mode=="work":
            reference={r["case"]:r for r in rows}
        if mode=="game":
            require(replay["asr_threads"]<=2 and replay["tts_threads"]<=4
                    and all(not r["gpu_enabled"] and
                            all(r[k]==reference[r["case"]][k] for k in ("input","answer","spoken"))
                            for r in rows), "Game reader, GPU reservation or mismatched tasks")
            result[mode].update(max_added_ms=round(max(
                r["local_ms"]-reference[r["case"]]["local_ms"] for r in rows),1),
                same_transcript=sum(norm(r["heard"])==norm(reference[r["case"]]["heard"]) for r in rows))
            for label,batch in (("game",rows),("work",list(reference.values()))):
                result[label].update(cpu_seconds=round(sum(r["process_cpu_ms"] for r in batch)/1000,2),
                                     gpu_turns=sum(r["gpu_enabled"] for r in batch))
    online=load("casual-current")
    require(len(online)>=5 and all(r["runtime_id"]==build and r["result"]=="ok" and r["backend"]=="Virtual"
            and r["mic"] and r["spoken"] and norm(r["heard"])==norm(r["question"])
            and r["total_ms"]>r["codex"] for r in online), "Live Codex reply")
    result["live_total"]=dict(stats([r["total_ms"] for r in online],3000),models=sorted({r["model"] for r in online}),
                              service_ms=[r["codex"] for r in online],fast_requested=all(r["fast_requested"] for r in online),
                              fast_supported=all(r["fast_supported"] for r in online),
                              underruns=sum(r["underruns"] for r in online),
                              worst_gap_ms=max(r["max_gap_ms"] for r in online))
    result["live_local"]=stats([r["local"] for r in online])
    return result


def features():
    for k in ("codex-proxy","codex-stdio"):
        r=load(k)
        require(r["read_matched"] and r["same_thread"] and norm(r["first_reply"])==norm(r["second_reply"])=="语音就绪",k)
    owner=load("session-ownership")
    require(owner["ok"] and owner["isolated"] and not owner["production_chats_opened"]
            and owner["parallel_independent_chats"] and owner["blocked_on_open"] and owner["released_on_close"],
            "Independent session reservation")
    live=load("handsfree")
    require(live["passed"] and live["stopped"] and live["echo_skipped"] and not live["portaudio"],"Hands-free")
    route=load("app-audio")
    require(route["ok"] and route["target_closed"] and not route["default_devices_used"],"Virtual microphone")
    address=load("address")
    require(address and all(r["action"]==r["expected"] for r in address), "Wake tests")
    components=load("component-install")
    require(components["test_install"] and not components["errors"] and not components["missing"],"Component installation")
    return dict(wake_examples=len(address),release_ms=owner["release_ms"],handsfree_sent=len(live["sent"]),
                app_attach_ms=route["app_attach_ms"],component_files=components["verified_files"])


def compare_tiers(normal, fast, build):
    require(len(normal)==len(fast)>=5, "Sample sizes differ")
    for a,b in zip(normal,fast,strict=True):
        require(all(a[k]==b[k] for k in ("question","model","effort","voice","transport","endpoint_ms")),
                "Different live questions or settings")
        require(not a["fast_requested"] and b["fast_requested"] and b["fast_supported"],
                "Expected normal and Fast, in that order")
        for r in (a,b):
            require(r["runtime_id"]==build and r["result"]=="ok" and r["backend"]=="Virtual" and
                    r["mic"] and r["spoken"] and norm(r["heard"])==norm(r["question"]) and
                    r["codex"]>0 and abs(r["total_ms"]-r["local"]-r["codex"])<=2,
                    "Invalid live measurement")
    local=stats([r["local"] for r in normal])
    all_in=dict(stats([r["total_ms"] for r in normal],3000),fast_requested=False,
                service_ms=[r["codex"] for r in normal],underruns=sum(r["underruns"] for r in normal),
                worst_gap_ms=max(r["max_gap_ms"] for r in normal))
    return dict(normal_local=local,normal_total=all_in)


def follow_up(sha):
    report=load("ui-gpu-replay")
    rows=report["rows"]
    require(report["executable_sha256"].lower()==sha and sorted(r["voice"] for r in rows)==
            ["rvc:miku","rvc:miku_soft","rvc:tianyi"] and all(virtual(r) and r["chars_in"]==r["chars_out"]==30
            and r["exit_code"]==int(not r["timing_pass"]) for r in rows), "Follow-up voice tests")
    return dict(audio_times(rows,"end_to_start_ms"),gpu_turns=sum(r["cuda"] for r in rows))


def main():
    exe=ROOT/"MayonakaVoice.exe"
    sha=digest(exe)
    build=runtime_id()
    with exe.open("rb") as f:
        require(f.read(2)==b"MZ" and exe.stat().st_size>1_000_000,"Invalid executable")
    for src in (ROOT/"main.py",ROOT/"MayonakaVoice.spec",ROOT/"assets/cuda.conf",ROOT/"assets/cpu.conf",
                ROOT/"assets/asr-compact.conf", ROOT/"native/windows_speech.cpp", ROOT/"native/process_audio.cpp",
                ROOT/"assets/Dot.ico",ROOT/"assets/mayonaka.lexicon",*(ROOT/"dot").glob("*.py")):
        require(src.stat().st_mtime_ns<=exe.stat().st_mtime_ns,"Rebuild after editing "+src.name)
    doc=dict(executable_sha256=sha,executable_bytes=exe.stat().st_size,runtime_id=build,
             desktop=desktop(sha),catalog=catalog(build),features=features(),timing=responses(build),
             previews=samples(build),local_links=links(),release=release(sha))
    doc["timing"].update(compare_tiers(load("casual-default-current"),load("casual-current"),build))
    doc["timing"]["voice_retest"]=follow_up(sha)
    tested=dict(desktop=doc["desktop"],**doc["timing"])
    issues=[key for key,v in tested.items() if v["within"]!=v["count"] or v.get("worst_gap_ms",0)
            or v.get("underruns",0) or v.get("max_added_ms",0)>=500]
    doc.update(functional_checks_passed=True, timing_checks_passed=not issues, timing_needs_review=issues)
    save(REPORTS/"summary.json",doc)
    print("Verified", sha, doc["catalog"]["offline"],"offline voices,",doc["local_links"],"links.")
    for name,r in tested.items():
        print(name, r["within"],"/",r["count"],"within",r["target_ms"],"ms, maximum",r["maximum_ms"])
    if issues:
        print("Timing targets not fully met:",", ".join(issues))
    return 2 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
