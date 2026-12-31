"""Exercise the private listening panel without playing sound or using a device."""
from __future__ import annotations

import csv
from hashlib import sha256
from io import BytesIO
import json
from time import perf_counter, sleep
import wave

from test_samples import (Page, QApplication, QUrl, QWebEngineProfile, QWebEngineSettings,
                          QWebEngineView, ROOT, WORK)
from webengine_preflight import require_renderer


def inspect_files(voice):
    folder = WORK / "training/delivery" / voice
    digests = dict(reversed(s.split("  ", 1)) for s in
                   (folder / "SHA256SUMS").read_text("utf8").splitlines() if s)
    rows = {}
    with (folder / "listening/ratings.csv").open(encoding="utf-8-sig") as f:
        for entry in list(csv.reader(f))[1:]:
            pair, title = entry[0], entry[2]
            rows[pair] = title
            for side in "AB":
                key = f"listening/{pair}-{side}.wav"
                data = (folder / key).read_bytes()
                assert sha256(data).hexdigest() == digests[key]
                with wave.open(BytesIO(data), "rb") as sound:
                    assert sound.getframerate() == 24000 and sound.getnchannels() == 1
                    assert 5000 <= sound.getnframes() <= 30 * 24000
    assert len(rows) == 9
    return rows


CHECK = r"""
window.addEventListener('load',async()=>{
 try {
  const [english,titles]=ARGUMENTS;
  const check=(ok,key)=>{if(!ok)throw Error(key)};
  if(english)$('lang').click();
  const seen=new Set();
  speech.muted=true;
  speech.play=async()=>{seen.add(speech.getAttribute('src'))};
  check(speech.volume===.38,'volume');
  for(let s=0;s<2;s++){
   for(let j=0;j<9;j++){
    const pair=phrases[j][0];
    check($('line').textContent===titles[s][pair] && idx===j && s===set,'line');
    check($('ratings').querySelectorAll('button').length===12,'choices');
    for(const side of ['A','B']){
     $(side.toLowerCase()).click();
     check(playing===side && seen.has('.work/training/delivery/'+sets[s]+'/listening/'+pair+'-'+side+'.wav'),'clip path');
    }
    document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
    check(!playing && !speech.hasAttribute('src'),'stop');
    $('ratings').querySelectorAll('button')[5].click();
    $('notes').value='=test\tabc';$('notes').dispatchEvent(new Event('input'));
    $('next').click();
   }
  }
  check(seen.size===36,'missing audio');
  $('lang').click();$('lang').click();
  check($('notes').value==='=test\tabc','notes retained');
  $('report').click();
  const t=$('export').value.split('\n');
  check(t.length===19 && t.slice(1).every(line=>line.split('\t').length===6 &&
        line.split('\t')[3]==='B' && line.endsWith("'=test abc")),'tsv');
  $('report').click();
  $('male').click();$('next').click();$('back').click();$('female').click();
  check(idx===0 && !set && $('back').disabled && $('summary').hidden,'navigation');
  $('ratings').querySelectorAll('button')[5].click();$('notes').value='';
  await document.fonts.ready;
  const width=document.documentElement.clientWidth;
  const clips=[...document.querySelectorAll('button,.panel,.row,.tabs,.choices')].filter(el=>el.scrollWidth>el.clientWidth+1);
  console.log('DOTCHECK '+JSON.stringify({lang:document.documentElement.lang, width, files:seen.size,
    pass:width===document.body.scrollWidth && !clips.length && document.documentElement.lang.startsWith(english?'en':'zh')}));
 } catch(e) {console.log('DOTCHECK '+JSON.stringify({error:String(e)}))}
});
"""


def main():
    require_renderer()
    titles = [inspect_files(v) for v in ("cinderella_cn", "worldfood_cn")]
    app = QApplication([])
    profile = QWebEngineProfile(app)
    profile.setHttpCacheType(QWebEngineProfile.MemoryHttpCache)
    assert profile.isOffTheRecord()
    page = Page(profile, app)
    page.rows = []
    page.setAudioMuted(True)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
    view = QWebEngineView()
    view.setPage(page)
    doc = ROOT / "Compare.html"
    try:
        for i, (eng, w, h) in enumerate(((False, 980, 990), (True, 960, 990),
                                       (True, 360, 1020), (False, 390, 990))):
            view.resize(w, h)
            view.show()
            script = CHECK.replace("ARGUMENTS", json.dumps([eng, titles]))
            html = doc.read_text(encoding="utf8").replace("</body>", "<script>"+script+"</script></body>")
            page.setHtml(html, QUrl.fromLocalFile(str(doc)))
            start = perf_counter()
            while (len(page.rows) == i or perf_counter()-start < .35) and perf_counter()-start < 10:
                app.processEvents()
                sleep(.005)
            assert len(page.rows) == i+1, "No test response"
            row = page.rows[-1]
            print(row, flush=True)
            assert view.grab().save(str(WORK / f"compare-{w}.png"))
            assert row.get("pass"), row
        result = dict(html_sha256=sha256(doc.read_bytes()).hexdigest(), rows=page.rows)
        (ROOT / "reports/compare-layout.json").write_text(json.dumps(result,indent=2)+"\n", encoding="utf8")
    finally:
        view.close()
        view.deleteLater()
        page.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    main()
