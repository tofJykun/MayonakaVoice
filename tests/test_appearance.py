from dataclasses import replace
import json
import pytest
from main import make_app
from dot import colors, fonts, theme
from dot.appearance import parse_rgb
from dot.settings import Settings
from dot.dialogs import SettingsDialog
from dot.setup_ui import SetupDialog, ComponentDialog
from dot.paths import TTS_HOME


@pytest.mark.parametrize("sample,expected",[
    ("95, 128, 255","#5F80FF"),(" 12 34 56 ","#0C2238"),("rgb(13, 0, 8)","#0D0008"),
    ("#abcDF0","#ABCDF0"),("ff00CF","#FF00CF"),("256,34,120",None),("-5,20,3",None),
    (" 3,4 ",None),("rgb(8 20 62",None),("200，120，70","#C87846"),("hello",None)])
def test_rgb(sample,expected):
    assert parse_rgb(sample)==expected


def test_rgb_step_buttons_and_translation():
    from dot.appearance import ColorDialog
    from PySide6.QtWidgets import QSpinBox,QLabel
    from PySide6.QtGui import QColor
    app=make_app()
    theme.apply(app,Settings(language="zh",theme="wine"))
    picker=ColorDialog(QColor("#8192AB"))
    picker.show()
    app.processEvents()
    assert any("基本颜色" in label.text() for label in picker.findChildren(QLabel))
    boxes=[box for box in picker.findChildren(QSpinBox) if box.isVisible()]
    assert len(boxes)==6
    for w in boxes:
        before=w.value()
        up,down=w.steppers
        assert up.isVisible() and down.isVisible() and not up.geometry().intersects(down.geometry())
        up.click()
        assert w.value()==before+1
        down.click()
        assert w.value()==before
    picker.reject()
    theme.apply(app,Settings())


def test_contrast_for_presets_and_adversarial_inputs():
    bad=[("#FFFFFF","#FFFFFF","#FFFFFF"),("#111111","#eeeeee","#DDDDDD"),
         ("#AAAAAA","#878787","#717171"),("#333333","#004444","#000000"),("#001000","#dd18ff","#FFFF00")]
    keys=[("ink","canvas"),("muted","canvas"),("railink","rail"),("railmuted","rail"),
          ("on","accent"),("on","over"),("on","down"),("railfieldink","railfield"),
          ("railbuttonink","railbutton"),("accentink","tint"),("link","canvas"),
          ("good","goodbg"),("danger","dangerbg"),("warn","warnbg"),("pickedink","picked")]
    for scheme in [*colors.PRESETS.values(),*(colors.custom_scheme(*v) for v in bad)]:
        resolved=colors.roles(scheme)
        assert "$" not in theme.stylesheet(scheme)
        for fg,bg in keys:
            assert colors.contrast(resolved[fg],resolved[bg])>=4.5,(scheme,fg,bg)
        assert colors.contrast(resolved["focus"],resolved["canvas"])>=3


def test_config_recovery_and_save(tmp_path):
    path=tmp_path/"settings.json"
    path.write_text(json.dumps(dict(theme="bad",color_ink="<script>",color_rail="#123456",font_family="a\nb")))
    cfg=Settings.read(path)
    assert cfg.theme==colors.DEFAULT and cfg.color_ink==Settings().color_ink
    assert cfg.color_rail=="#123456" and not cfg.font_family
    cfg=replace(cfg,theme="custom",font_family="Example")
    cfg.save(path)
    assert Settings.read(path)==cfg


def test_preset_preview_custom_edit_and_cancel(monkeypatch,tmp_path):
    app=make_app()
    cfg=Settings()
    monkeypatch.setattr(fonts,"FOLDER",tmp_path)
    theme.apply(app,cfg)
    old=colors.current()
    d=SettingsDialog(None,cfg,lambda _:None)
    d.tabs.setCurrentWidget(d.appearance)
    a=d.appearance
    a.presets["wine"].click()
    assert colors.current()==colors.PRESETS["wine"]
    a.copy_colors.click()
    assert d.cfg.theme=="custom" and d.cfg.color_rail==colors.current().rail
    box=a.fields["canvas"]
    box.text.setText("239, 145, 11")
    assert box.commit()
    assert d.cfg.color_canvas=="#EF910B"
    assert cfg.color_canvas!="#EF910B"
    box.text.setText("266, 14, 200")
    assert not a.validate()
    d.reject()
    assert colors.current()==old
    assert cfg==Settings()


def test_accept_and_reset(monkeypatch,tmp_path):
    app=make_app()
    monkeypatch.setattr(fonts,"FOLDER",tmp_path)
    cfg=Settings(theme="chestnut")
    theme.apply(app,cfg)
    d=SettingsDialog(None,cfg,lambda _:None)
    d.appearance.reset()
    d.save_settings()
    assert colors.current()==colors.PRESETS[colors.DEFAULT]
    assert d.cfg.theme==colors.DEFAULT


def test_font_validation_and_no_global_install(tmp_path):
    app=make_app()
    f=tmp_path/"invalid.ttf"
    f.write_bytes(b"bad"*1024)
    with pytest.raises(ValueError):
        fonts.import_font(f,tmp_path/"Fonts")
    assert not fonts.imported(tmp_path/"Fonts")
    assert app.font().family()


def test_installer_dialog_preserves_qt_virtuals():
    app=make_app()
    d=SetupDialog(None)
    c=ComponentDialog(d,TTS_HOME)
    assert callable(c.event) and callable(c.result)
    c.show()
    app.processEvents()
    assert c.start.isEnabled()
    c.reject()
    d.reject()
