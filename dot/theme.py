"""Qt widget styles resolved from one coherent scheme for both application surfaces."""
from functools import lru_cache
from string import Template

from . import colors

_QSS = Template("""
* { font-size: 14px; color: $ink; }
QWidget { background:transparent; }
QMainWindow, QDialog, QWidget#main { background: $canvas; }
QToolTip { background: $tooltip; color: $tooltipink; padding: 5px; border: none; }
QWidget#rail { background: $rail; border-right: 1px solid $railborder; }
QFrame#line { background: $line; max-height: 1px; min-height: 1px; }
QLabel#brand { font-size: 16px; font-weight: 700; color: $ink; }
QPushButton#mode { color:$field; background:$soft; border-radius:9px; padding:4px 11px; font-size:13px; }
QPushButton#mode:checked { color:$accentink; background:$tint; font-weight:600; }
QPushButton#mode:hover { background:$hover; }
QPushButton#mode:disabled { color:$idleink; }
QLabel#caption { font-size: 12px; color:$muted; font-weight: 500; }
QLabel#muted { font-size: 13px; color: $muted; }
QLabel#small { font-size: 12px; color: $muted; }
QLabel#headline { font-size: 26px; color:$ink; font-weight: 600; }
QLabel#heading { font-size: 17px; font-weight: 600; color: $ink; }
QLabel#title { font-size: 15px; font-weight: 600; color: $ink; }
QLabel#dialogtitle { font-size: 21px; font-weight: 600; }
QLabel#field { font-size: 13px; color: $field; }
QLabel#connected { color:$good; background:$goodbg; padding: 5px 10px; font-size:12px; border-radius:11px; }
QLabel#neutral { color:$muted; background:$soft; padding: 5px 10px; font-size:12px; border-radius:11px; }
QLabel#notice { color:$warn; background:$warnbg; padding:9px 12px; font-size:13px; border-radius:8px; }
QLabel#timing { color:$muted; font-size:12px; }
QPushButton { border:0; border-radius:8px; padding: 5px 8px; font-weight: 500; }
QPushButton:disabled { color:$idleink; }
QPushButton#plain:hover, QPushButton#sidemenu:hover { background: $hover; }
QPushButton#plain:pressed { background:$picked; }
QPushButton#sidemenu { text-align:left; padding-left:10px; border-radius:9px; color:$field; }
QPushButton#new { color:$accentink; background:$tint; font-weight:600; border:1px solid $border; padding:9px 10px; border-radius:11px; }
QPushButton#new:hover { background:$picked; }
QPushButton#primary, QPushButton#talk, QPushButton#send { color:$on; background:$accent; border-radius:10px; padding:9px 17px; font-weight:600; }
QPushButton#primary:hover, QPushButton#talk:hover, QPushButton#send:hover { background:$over; }
QPushButton#primary:pressed, QPushButton#talk:pressed, QPushButton#send:pressed { background:$down; }
QPushButton#primary:disabled, QPushButton#talk:disabled, QPushButton#send:disabled { background:$idle; color:$idleink; }
QPushButton#talk { padding:11px 23px; border-radius:24px; font-size:15px; }
QPushButton#stop { padding:11px 23px; color:$danger; background:$dangerbg; border-radius:24px; font-size:15px; font-weight:600;}
QPushButton#stop:hover {background:$dangerbg;}
QPushButton#send { padding:0; border-radius:17px; }
QPushButton#light { color:$field; background:$soft; border:1px solid $line; border-radius:9px; }
QPushButton#light:hover { background:$hover; }
QPushButton#chip { background:$tint; color:$accentink; border-radius:17px; padding:4px 30px 4px 13px; font-size:13px; }
QPushButton#chip:hover { background:$hover; }
QPushButton#circle { background:$soft; padding:0; border-radius:17px; }
QPushButton#circle:hover { background:$hover; }
QPushButton#smallplay { background:$tint; padding:0; border-radius:14px; }
QPushButton#smallplay:hover { background:$hover; }
QFrame#searchBox { border-radius:9px; border:1px solid $border; background: $canvas; }
QFrame#compose { border:1px solid $border; border-radius:22px; background:$raised; }
QFrame#compose[focus="true"] { border:1px solid $focus; background:$canvas; }
QLineEdit, QPlainTextEdit { border:1px solid $border; border-radius:9px; padding:7px 10px; background:$canvas; selection-background-color:$accent; selection-color:$on; }
QLineEdit:focus, QPlainTextEdit:focus {border:1px solid $focus;}
QLineEdit#bare, QPlainTextEdit#bare { border:0; background:transparent; padding:1px; }
QLineEdit#search { border:0; background:transparent; font-size:13px; padding:0; }
QListWidget { border:none; outline:none; background:transparent; }
QListWidget::item { color: $field; padding-left: 8px; padding-right: 6px; margin:1px 0; height:38px; border-radius:9px; }
QListWidget::item:hover { background:$hover; }
QListWidget::item:selected { background:$picked; color:$pickedink; }
QListWidget::item:disabled {color:$idleink;}
QComboBox { border:1px solid $border; background:$canvas; padding: 6px 9px; border-radius:8px; min-height:20px; }
QComboBox:hover {border-color:$focus;}
QComboBox::drop-down {width:25px; border:0;}
QComboBox QAbstractItemView { background:$canvas; border:1px solid $border; selection-background-color:$picked; selection-color:$pickedink; outline:none; }
QComboBox QAbstractItemView::item { padding:6px; min-height:23px; }
QCheckBox {spacing:10px; font-size:14px; color:$ink;}
QCheckBox::indicator {width:17px; height:17px; border:1px solid $border; border-radius:6px; background:$canvas;}
QCheckBox::indicator:checked { background:$accent; border:1px solid $accent; }
QScrollArea { border:none; }
QScrollBar:vertical { background:transparent; width:7px; margin:2px 0;}
QScrollBar::handle:vertical { background:$handle; border-radius:3px; min-height:32px; }
QScrollBar::handle:vertical:hover { background:$switch; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none;}
QSlider::groove:horizontal { height:5px; border-radius:2px; background:$line; }
QSlider::sub-page:horizontal { background:$accent; border-radius:2px; }
QSlider::handle:horizontal { width:15px; margin:-5px 0; background:$accent; border-radius:7px; }
QFrame#userBubble {background:$tint; border-radius:16px; }
QFrame#agentBubble {background:$soft; border-radius:16px; }
QLabel#body { font-size:15px; color:$ink; padding:1px 0px; }
QFrame#note {background:$soft; border-radius:10px;}
QFrame#row {background:$raised; border:1px solid $line; border-radius:12px;}
QTabWidget::pane { border:0; }
QTabBar::tab { color:$muted; padding:9px 8px; border-bottom:2px solid $line; }
QTabBar::tab:selected { color:$link; border-bottom-color:$accent; font-weight:600; }
QTabBar::tab:hover { background:$hover; }
QWidget#rail QLabel, QWidget#rail QPushButton, QWidget#rail QListWidget::item { color:$railink; }
QWidget#rail QLabel#brand { color:$railink; }
QWidget#rail QLabel#caption { color:$railmuted; }
QWidget#rail QFrame#line { background:$railborder; }
QWidget#rail QPushButton#plain:hover, QWidget#rail QPushButton#sidemenu:hover,
QWidget#rail QListWidget::item:hover { background:$railhover; color:$railink; }
QWidget#rail QListWidget::item:selected { background:$railsel; color:$railselink; }
QWidget#rail QFrame#searchBox { background:$railfield; border-color:$railborder; }
QWidget#rail QLineEdit#search { color:$railfieldink; placeholder-text-color:$railhint; }
QWidget#rail QPushButton#new { background:$railbutton; color:$railbuttonink; border-color:$railborder; }
QWidget#rail QPushButton#new:hover { background:$railpressed; }
QWidget#rail QPushButton:disabled { color:$railmuted; }
QLineEdit, QPlainTextEdit { placeholder-text-color:$muted; }
QLineEdit[badColor="true"] { border:2px solid $danger; }
QSpinBox, QDoubleSpinBox { border:1px solid $border; border-radius:7px; background:$canvas; padding:4px 5px; }
QDoubleSpinBox:focus { border-color:$focus; }
QColorDialog QSpinBox { padding-right:23px; }
QColorDialog QtPrivate--QWellArray { background:$border; }
QToolButton#rgbStep { color:$ink; background:$soft; border:0; border-radius:3px; padding:0; font-size:12px; font-weight:600; }
QToolButton#rgbStep:hover { color:$pickedink; background:$picked; }
QToolButton#rgbStep:pressed { color:$on; background:$accent; }
QProgressBar { background:$soft; border-radius:5px; border:1px solid $line; text-align:center; }
QProgressBar::chunk { background:$accent; border-radius:4px; }
QPushButton#preset { background:$raised; border:1px solid $border; border-radius:11px; padding:6px 4px; }
QPushButton#preset:checked { background:$tint; border:2px solid $focus; color:$accentink; font-weight:600; }
QPushButton#preset:hover { border:1px solid $focus; }
QPushButton#preset:checked:hover { border:2px solid $focus; }
QPushButton#plain:focus, QPushButton#sidemenu:focus { border:1px solid $focus; }
QWidget#rail QPushButton:focus { border:1px solid $railmuted; }
QGroupBox { border:1px solid $border; border-radius:8px; margin-top:9px; padding-top:10px; }
QGroupBox::title { subcontrol-origin:margin; left:9px; padding:1px 6px; }
QMenu { background:$canvas; color:$ink; border:1px solid $border; }
QMenu::item:selected { background:$picked; color:$pickedink; }
QFrame#agentBubble QLabel#body { color:$panelink; }
QFrame#userBubble QLabel#body { color:$pickedink; }
""")


@lru_cache(maxsize=48)
def stylesheet(scheme):
    return _QSS.substitute(colors.roles(scheme))


def translations(app,en):
    """Translate Qt's own color picker, file dialog and standard action buttons."""
    from PySide6.QtCore import QLibraryInfo, QTranslator
    from pathlib import Path
    from PySide6 import __file__ as pyside_file
    if getattr(app,"_mayonaka_en",None) is en:
        return
    previous=getattr(app,"_mayonaka_translator",None)
    if previous:
        app.removeTranslator(previous)
        previous.deleteLater()
        app._mayonaka_translator=None
    if not en:
        t=QTranslator(app)
        for root in (Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath)),Path(pyside_file).parent/"translations"):
            if t.load(str(root/"qtbase_zh_CN.qm")):
                app.installTranslator(t)
                app._mayonaka_translator=t
                break
    app._mayonaka_en=en


def apply(app,cfg,*,force=False):
    from PySide6.QtGui import QIcon, QPalette, QColor
    from . import fonts, visuals
    translations(app,cfg.en)
    s=colors.scheme(cfg)
    key=(s,cfg.font_family)
    if getattr(app,"_mayonaka_style",None)==key and not force:
        return
    colors.use(s)
    fonts.bootstrap()
    app.setFont(fonts.face(cfg.font_family))
    palette=app.palette()
    values=colors.roles(s)
    for role,key_name in [(QPalette.Window,"canvas"),(QPalette.Base,"canvas"),(QPalette.Text,"ink"),
            (QPalette.WindowText,"ink"),(QPalette.PlaceholderText,"muted"),(QPalette.Button,"soft"),
            (QPalette.ButtonText,"ink"),(QPalette.Highlight,"accent"),(QPalette.HighlightedText,"on"),
            (QPalette.AlternateBase,"soft"),(QPalette.Link,"link"),(QPalette.BrightText,"on"),
            (QPalette.ToolTipBase,"tooltip"),(QPalette.ToolTipText,"tooltipink")]:
        palette.setColor(role,QColor(values[key_name]))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(s))
    app.setWindowIcon(QIcon(visuals.logo(192)))
    app._mayonaka_style=key
    for window in app.topLevelWidgets():
        if window.property("mayonakaWindow"):
            visuals.recolor(window)
