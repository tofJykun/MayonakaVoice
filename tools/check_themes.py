"""Render every theme from live widgets, with and without the example local Chinese font."""
from pathlib import Path
import os,sys,json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from main import make_app
from dot import colors,fonts,theme
from dot.settings import Settings
from dot.window import Window
from dot.dialogs import SettingsDialog,VoicePicker
from dot.appearance import ColorDialog
from PySide6.QtGui import QColor

def check():
    from dot import audio
    audio.use_virtual_audio()
    app=make_app()
    folder=ROOT/".work/themes"
    folder.mkdir(parents=True,exist_ok=True)
    report={}
    def grab(w,name):
        for _ in range(4):
            app.processEvents()
        assert w.grab().save(str(folder/(name+".png")))
    for key in [*colors.PRESETS,"custom"]:
        cfg=Settings(theme=key,color_canvas="#172C2C",color_rail="#B9DED3",color_ink="#DBF5EB")
        if key=="custom" and fonts.imported():
            cfg.font_family=next(iter(fonts.imported()))
        window=Window(cfg,autostart=False,writable=False)
        window.loaded=window.warm=window.connected=True
        window.resize(1088,740)
        window.populate([{"id":str(i+1),"title":title,"cwd":str(ROOT)} for i,title in enumerate((
            "整理今天的工作计划","语音助手界面设计","Python 数据处理","准备下周的组会报告","Comparing speech models","给旅行照片分类"))])
        window.update_controls()
        window.show()
        window.talk.setFocus()
        grab(window,key+"-home")
        window.ctrl.codex.selected = window.ctrl.codex.attached = "3"
        window._ready_chat("3","Python 数据处理",[
            ("user","用一句话介绍一下这个程序。"),
            ("agent","你可以直接和 Codex 说话，我会把它的回复读给你听。"),
            ("user","我可以继续之前的对话吗？"),
            ("agent","可以。在左侧选择最近的会话，或者粘贴会话 ID，就能接着聊。")],str(ROOT))
        window.update_controls()
        grab(window,key+"-chat")
        d=SettingsDialog(window,cfg,lambda _:None)
        d.tabs.setCurrentWidget(d.appearance)
        d.show()
        grab(d,key+"-settings")
        if key in ("wine","sky","custom"):
            dialog=ColorDialog(QColor(cfg.color_rail),d)
            dialog.show()
            grab(dialog,key+"-rgb-zh")
            dialog.reject()
            d.tabs.setCurrentWidget(d.cloud_page)
            d.cloud_switch.setChecked(True)
            grab(d,key+"-cloud")
            d.cloud_switch.setChecked(False)
        d.tabs.setCurrentIndex(0)
        grab(d,key+"-speech")
        d.reject()
        d.deleteLater()
        if key in ("wine","sky","chestnut","custom"):
            p=VoicePicker(window,cfg,lambda *_:None,lambda:None)
            p.show()
            grab(p,key+"-picker")
            p.reject()
            p.deleteLater()
        if key in ("wine","sky","custom"):
            window.language()
            window.resize(825,625)
            grab(window,key+"-small-en")
            d=SettingsDialog(window,window.cfg,lambda _:None)
            d.tabs.setCurrentWidget(d.appearance)
            d.show()
            grab(d,key+"-settings-en")
            d.tabs.setCurrentWidget(d.cloud_page)
            grab(d,key+"-cloud-en")
            dialog=ColorDialog(QColor(cfg.color_rail),d)
            dialog.show()
            grab(dialog,key+"-rgb")
            dialog.reject()
            d.reject()
            d.deleteLater()
        r=colors.roles(colors.scheme(cfg))
        check_pairs=[("ink","canvas"),("muted","canvas"),("field","canvas"),("railink","rail"),
              ("railmuted","rail"),("railfieldink","railfield"),("railhint","railfield"),
              ("railbuttonink","railbutton"),("railselink","railsel"),("on","accent"),
              ("on","over"),("on","down"),("good","goodbg"),("danger","dangerbg"),
              ("warn","warnbg"),("idleink","idle"),("accentink","tint"),("link","canvas"),
              ("pickedink","picked"),("panelink","soft")]
        pairs={a+"/"+b:round(colors.contrast(r[a],r[b]),3) for a,b in check_pairs}
        report[key]=dict(contrast=pairs,low=min(pairs.values()),family=app.font().family(),
                         fields={k:r[k] for k in ("canvas","rail","ink","accent")})
        print(key,report[key]["low"],report[key]["family"],flush=True)
        window.close()
        window.deleteLater()
        app.processEvents()
    (ROOT/"reports/themes.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    if min(x["low"] for x in report.values())<4.5:
        raise ValueError("Insufficient contrast")


if __name__=="__main__":
    check()
