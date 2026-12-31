"""Check a private, offscreen preview layout. Never play audio by default."""
from __future__ import annotations

import json
import os
from pathlib import Path
from collections import Counter
import sys
os.environ["OPENBLAS_NUM_THREADS"] = "1"
from time import perf_counter as clock, sleep
from make_waveforms import index
from webengine_preflight import require_renderer

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work"
sys.path.insert(0, str(WORK / "render"))
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_OPENGL="software",
                  QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-background-networking --mute-audio")
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView


CHECK = r"""
async function checkLocalPage(locale, filter, testPlayback) {
    player.muted=true;
    const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
    async function until(cond,what){
        for(let i=0;i<160;i++){
            if(cond())return;
            await delay(20);
        }
        throw new Error(what);
    }
    const sounds=testPlayback ? await Promise.all(DOT_SAMPLES.map(v=>new Promise(resolve=>{
        const a=new Audio();
        a.muted=true;
        a.onloadedmetadata=()=>resolve(Math.abs(v.seconds-a.duration)<.02);
        a.onerror=()=>resolve(false);
        a.preload='metadata';
        a.src=v.file;
    }))) : [];
    let played=0, seeked=false, volumeChanged=false, paused=false, stopped=false;
    if(testPlayback){
        const buttons=[...document.querySelectorAll('article button.play')];
        for(const [i,b] of buttons.entries()){
            b.click();
            await until(()=>current && current.data === DOT_SAMPLES[i] && !player.paused &&
                player.readyState>=2 && player.currentTime>.035 && b.getAttribute('aria-pressed')==='true',
                'Playback failed on sample '+i);
            played++;
        }
        const last=buttons[buttons.length-1];
        const slider=current.seek;
        slider.value=550;
        slider.dispatchEvent(new Event('change'));
        await until(()=>player.currentTime/player.duration>=.53 && !player.seeking, 'Seek failed');
        seeked=true;
        last.click();
        await until(()=>player.paused && last.getAttribute('aria-pressed')==='false', 'Pause failed');
        paused=true;
        last.click();
        await until(()=>!player.paused, 'Resume failed');
        document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
        stopped=current===null && player.paused && slider.value==='0';
        const volume=document.querySelector('#volume');
        const original=volume.value;
        volume.value=31;
        volume.dispatchEvent(new Event('input'));
        volumeChanged=Math.abs(player.volume-.31)<.001 && document.querySelector('#vol').textContent==='31%';
        volume.value=original;
        volume.dispatchEvent(new Event('input'));
    }
    const search=document.querySelector('#search');
    search.value='rvc:miku';
    search.dispatchEvent(new Event('input'));
    const filtered=document.querySelectorAll('article').length;
    if(filtered!==DOT_SAMPLES.filter(v=>v.key.includes('rvc:miku')).length)throw new Error('ID filter');
    search.value='不存在的音色编号';
    search.dispatchEvent(new Event('input'));
    if(document.querySelectorAll('article').length||!document.querySelector('#notice').textContent)throw new Error('Empty state');
    search.value='';
    search.dispatchEvent(new Event('input'));
    if(locale==='en')document.querySelector('#lang').click();
    document.querySelector('[data-filter="'+filter+'"]').click();
    await document.fonts.ready;
    await Promise.all([...document.images].map(im=>im.decode()));
    const evidence=[...document.querySelectorAll('article .evidence')].map(t=>t.textContent);
    const expected=DOT_SAMPLES.filter(v=>(group==='all'||v.group===group)&&v.evidence?.[0])
                              .map(v=>v.evidence[locale==='en'?1:0]);
    if(JSON.stringify(evidence)!==JSON.stringify(expected))throw new Error('Missing evidence labels');
    const clips=[...document.querySelectorAll('h3,.code,.evidence,.name,.time,.sample,.keys,nav')].filter(t=>
        t.scrollWidth>t.clientWidth+2 && getComputedStyle(t).display!=='inline');
    return {lang:document.documentElement.lang,group,
            visible:document.querySelectorAll('article').length,
            width:document.documentElement.clientWidth, full:document.body.scrollWidth,
            height:document.body.scrollHeight,badLayout:clips.map(t=>t.className||t.tagName),
            audios:sounds.filter(Boolean).length,images:[...document.images].filter(i=>i.naturalWidth).length,
            labels:evidence.length,played,seeked,volumeChanged,paused,stopped};
}
window.addEventListener('load',()=>checkLocalPage(...ARGUMENTS)
    .then(row=>console.log('DOTCHECK '+JSON.stringify(row)))
    .catch(e=>console.log('DOTCHECK '+JSON.stringify({error:String(e)}))));
"""


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):
        if message.startswith("DOTCHECK "):
            self.rows.append(json.loads(message[9:]))
        elif "Error" in str(level):
            print("Page", line, message[:240], flush=True)


def main():
    require_renderer()
    playback = "--playback" in sys.argv
    app = QApplication([])
    profile = QWebEngineProfile(app)
    profile.setHttpCacheType(QWebEngineProfile.MemoryHttpCache)
    assert profile.isOffTheRecord()
    page = Page(profile, app)
    page.rows = []
    page.setAudioMuted(True)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
    page.settings().setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
    view = QWebEngineView()
    view.setPage(page)

    def cycle(sec):
        until = clock()+sec
        while clock() < until:
            app.processEvents()
            sleep(.005)

    doc = (ROOT / "Start.html").read_text(encoding="utf-8")
    rows = index()
    counts = Counter(r["group"] for r in rows)
    states = [("zh",1200,1080,"all",len(rows)), ("en",1000,880,"character",counts["character"]),
              ("zh",390,944,"all",len(rows)), ("en",390,940,"native",counts["native"])]
    try:
        for i, (lang, width, height, group, count) in enumerate(states):
            view.resize(width, height)
            view.show()
            script = CHECK.replace("ARGUMENTS", json.dumps([lang, group, playback and i == 0]))
            html = doc.replace("</body>", "<script>"+script+"</script></body>")
            page.setHtml(html, QUrl.fromLocalFile(str(ROOT / "Start.html")))
            start = clock()
            while len(page.rows) == i and clock()-start < 35:
                cycle(.04)
            cycle(.20)
            assert len(page.rows) == i+1, "No page check result"
            row = page.rows[-1]
            print(row, flush=True)
            assert "error" not in row, row
            assert view.grab().save(str(WORK / f"sample-page-{lang}-{width}.png"))
            row["pass"] = (row["visible"] == count and row["width"] == row["full"]
                           and row["images"] == 2 and not row["badLayout"]
                           and row["group"] == group and row["lang"].startswith(lang))
            if playback and i == 0:
                row["pass"] &= row["audios"] == len(rows) and row["played"] == len(rows) and all(row[k] for k in
                                                            ("seeked", "volumeChanged", "paused", "stopped"))
        assert all(row["pass"] for row in page.rows)
        (ROOT / "reports").mkdir(exist_ok=True)
        report = "sample-playback.json" if playback else "sample-layout.json"
        (ROOT / "reports" / report).write_text(json.dumps(page.rows, indent=2)+"\n", encoding="utf-8")
        (ROOT / "docs/listening.png").write_bytes((WORK / "sample-page-zh-1200.png").read_bytes())
    finally:
        view.close()
        view.deleteLater()
        page.deleteLater()
        cycle(.1)


if __name__ == "__main__":
    main()
