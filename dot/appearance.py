"""Live-preview color and application-font preferences. No changes to Windows' global palette."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re

from PySide6.QtCore import Qt, QSize, QRectF, Signal, QEvent
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
    QPushButton, QButtonGroup, QFileDialog, QMessageBox, QColorDialog, QApplication, QSizePolicy,
    QAbstractSpinBox, QSpinBox, QToolButton)

from . import colors,fonts,theme
from .visuals import button,label


def parse_rgb(text):
    text=text.strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}",text):
        return "#"+text.lstrip("#").upper()
    parts=re.fullmatch(r"(?i)(?:rgb\()?\s*(\d{1,3})[\s,，]+(\d{1,3})[\s,，]+(\d{1,3})\s*\)?",text)
    if not parts or text.lower().startswith("rgb(")!=text.endswith(")"):
        return None
    nums=tuple(map(int,parts.groups()))
    return colors.hex_color(nums) if max(nums)<=255 else None


def _swatch(value):
    image=QPixmap(70,44)
    image.fill(Qt.transparent)
    p=QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(colors.mix(value,colors.best(value),.25)),1.8))
    p.setBrush(QColor(value))
    p.drawRoundedRect(QRectF(1,1,68,42),10,10)
    p.end()
    image.setDevicePixelRatio(2)
    return QIcon(image)


class PresetButton(QPushButton):
    def __init__(self,scheme,title):
        super().__init__(title)
        self.setObjectName("preset")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setFixedHeight(83)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.scheme=scheme

    def sizeHint(self):
        return QSize(98,83)

    def minimumSizeHint(self):
        return QSize(74,83)

    def paintEvent(self,event):
        # Paint the real panel colors, an example of text, and a primary control.
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        selected=self.isChecked()
        p.setPen(QPen(QColor(colors.color("focus" if selected or self.hasFocus() else "border")),2 if selected else 1))
        p.setBrush(QColor(colors.color("tint" if selected else "hover" if self.underMouse() else "raised")))
        p.drawRoundedRect(QRectF(1,1,self.width()-2,self.height()-2),10,10)
        preview=QRectF(9,9,self.width()-18,42)
        r=colors.roles(self.scheme)
        p.setPen(QPen(QColor(colors.mix(r["canvas"],r["ink"],.22)),.9))
        p.setBrush(QColor(r["canvas"]))
        p.drawRoundedRect(preview,5,5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(r["rail"]))
        p.drawRoundedRect(QRectF(10,10,preview.width()*.29,40),4,4)
        p.drawRect(QRectF(16,10,preview.width()*.29-6,40))
        p.setBrush(QColor(r["railink"]))
        for n in range(3):
            p.drawRoundedRect(QRectF(14,17+n*7,preview.width()*(.17 if n!=2 else .12),2.2),1,1)
        p.setBrush(QColor(r["ink"]))
        p.drawRoundedRect(QRectF(preview.left()+preview.width()*.42,18,preview.width()*.42,2.8),1.4,1.4)
        p.setBrush(QColor(r["muted"]))
        p.drawRoundedRect(QRectF(preview.left()+preview.width()*.42,25,preview.width()*.29,2),1,1)
        p.setBrush(QColor(r["accent"]))
        p.drawRoundedRect(QRectF(preview.left()+preview.width()*.42,33,preview.width()*.27,9),4,4)
        font=QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.DemiBold if selected else QFont.Normal)
        p.setFont(font)
        p.setPen(QColor(colors.color("accentink" if selected else "ink")))
        p.drawText(QRectF(2,53,self.width()-4,24),Qt.AlignCenter,self.text())
        p.end()


class ColorDialog(QColorDialog):
    """Keep the color picker keyboard-accessible with visible, theme-aware steppers."""
    def __init__(self,color,parent=None):
        super().__init__(color,parent)
        self.setOption(QColorDialog.DontUseNativeDialog,True)
        for well in self.findChildren(QWidget):
            if well.metaObject().className().endswith("QWellArray"):
                well.setAttribute(Qt.WA_StyledBackground,True)
        for box in self.findChildren(QSpinBox):
            box.setButtonSymbols(QAbstractSpinBox.NoButtons)
            box.setMinimumWidth(75)
            buttons=[]
            for increment in (True,False):
                button=QToolButton(box)
                button.setObjectName("rgbStep")
                button.setAutoRepeat(True)
                button.setFocusPolicy(Qt.NoFocus)
                button.setText("+" if increment else "−")
                button.setAccessibleName(button.text())
                button.clicked.connect(box.stepUp if increment else box.stepDown)
                buttons.append(button)
            box.steppers=buttons
            box.installEventFilter(self)
            self._place(box)

    @staticmethod
    def _place(box):
        height=box.height()//2
        top,bottom=box.steppers
        top.setGeometry(box.width()-22,1,18,height-1)
        bottom.setGeometry(box.width()-22,height,18,box.height()-height-1)
        top.raise_()
        bottom.raise_()

    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Resize,QEvent.Show) and hasattr(obj,"steppers"):
            self._place(obj)
        return super().eventFilter(obj,event)


class ColorEntry(QWidget):
    edited = Signal(str)

    def __init__(self,name,value,tr):
        super().__init__()
        self.tr2=tr
        self.title=name
        self.name=label(name,"field")
        self.text=QLineEdit()
        self.text.setMaxLength(25)
        self.text.setMinimumWidth(112)
        self.text.setAccessibleName(name)
        self.text.setToolTip(tr("可输入 128, 180, 240 或 #80B4F0","Enter 128, 180, 240 or #80B4F0"))
        self.text.editingFinished.connect(self.commit)
        self.picker=button("",style="light")
        self.picker.setFixedSize(50,35)
        self.picker.setIconSize(QSize(35,22))
        self.picker.setAccessibleName(tr("选择","Choose ")+name)
        self.picker.clicked.connect(self.choose)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(6)
        layout.addWidget(self.name)
        row=QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.picker)
        row.addWidget(self.text,1)
        layout.addLayout(row)
        self.set_value(value)

    def set_value(self,value):
        self.value=value
        self.picker.setIcon(_swatch(value))
        self.picker.setToolTip(value+"  ·  "+self.tr2("打开色盘","Open color picker"))
        self.text.setText(", ".join(str(x) for x in colors.rgb(value)))

    def commit(self):
        color=parse_rgb(self.text.text())
        if color is None:
            self.text.setToolTip(self.tr2("请输入 0 到 255 的三个整数，或六位十六进制颜色。",
                                        "Enter three integers from 0 to 255 or six hex digits."))
            self.text.setProperty("badColor",True)
            self.text.style().unpolish(self.text)
            self.text.style().polish(self.text)
            return False
        old=self.value
        self.text.setProperty("badColor",False)
        self.text.style().unpolish(self.text)
        self.text.style().polish(self.text)
        self.set_value(color)
        if color!=old:
            self.edited.emit(color)
        return True

    def choose(self):
        dialog=ColorDialog(QColor(self.value),self)
        dialog.setWindowTitle(self.title+" · RGB")
        if dialog.exec()==QColorDialog.Accepted:
            selected=dialog.selectedColor()
            if selected.isValid():
                self.text.setText(selected.name())
                self.commit()
        dialog.deleteLater()


class Appearance(QWidget):
    def __init__(self,owner):
        super().__init__()
        from .dialogs import Combo,explanation
        self.original=replace(owner.cfg)
        self.cfg=owner.cfg
        self.owner_dialog=owner
        tr=self.tr2=owner.tr2
        box=QVBoxLayout(self)
        box.setContentsMargins(0,15,0,4)
        box.setSpacing(12)
        row=QHBoxLayout()
        row.setSpacing(8)
        self.group=QButtonGroup(self)
        self.presets={}
        for key,definition in {**colors.PRESETS,"custom":self.custom()}.items():
            b=PresetButton(definition,definition.en if self.cfg.en else definition.zh)
            self.presets[key]=b
            self.group.addButton(b)
            b.setChecked(self.cfg.theme==key)
            b.clicked.connect(lambda checked=False,k=key:self.pick(k))
            row.addWidget(b,1)
        box.addLayout(row)
        head=QHBoxLayout()
        head.addWidget(label(tr("自定义颜色","Custom colors"),"title"))
        head.addStretch()
        self.copy_colors=button("copy",tr(" 复制当前配色"," Use current colors"),size=15)
        self.copy_colors.clicked.connect(self.copy_current)
        head.addWidget(self.copy_colors)
        box.addLayout(head)
        row=QHBoxLayout()
        row.setSpacing(18)
        self.fields={}
        for key,names in (("canvas",("主界面","Main view")),("rail",("侧栏","Sidebar")),("ink",("文字","Text"))):
            control=ColorEntry(tr(*names),getattr(self.cfg,"color_"+key),tr)
            control.edited.connect(lambda value,k=key:self.change(k,value))
            self.fields[key]=control
            row.addWidget(control,1)
        box.addLayout(row)
        self.hint=explanation("")
        self.hint.setMinimumHeight(35)
        box.addWidget(self.hint)
        from .dialogs import line
        box.addWidget(line())
        row=QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(label(tr("界面字体","Interface font"),"title"))
        self.family=Combo()
        self.fill_fonts(self.cfg.font_family)
        self.family.currentIndexChanged.connect(self.change_font)
        row.addWidget(self.family,1)
        self.add=button("folder",tr(" 导入字体"," Import font"),size=16,style="light")
        self.add.clicked.connect(self.open_font)
        row.addWidget(self.add)
        box.addLayout(row)
        self.demo=label(tr("你好，今夜月色很美。   MayonakaVoice   0123456789",
                           "MayonakaVoice   0123456789    你好，今夜月色很美。"),"heading")
        self.demo.setAlignment(Qt.AlignCenter)
        self.demo.setMinimumHeight(38)
        box.addWidget(self.demo)
        row=QHBoxLayout()
        row.addWidget(explanation(tr("实时预览。取消会还原配色和字体。","Live preview. Cancel restores the previous theme and font.")),1)
        reset=button("refresh",tr(" 恢复默认"," Reset appearance"),size=14)
        reset.clicked.connect(self.reset)
        row.addWidget(reset)
        box.addLayout(row)
        box.addStretch()
        self.update_hint()

    def custom(self):
        return colors.custom_scheme(*(getattr(self.cfg,"color_"+k) for k in colors.CUSTOM))

    def copy_current(self):
        for k in colors.CUSTOM:
            new=getattr(colors.scheme(self.cfg),k)
            setattr(self.cfg,"color_"+k,new)
            self.fields[k].set_value(new)
        self.pick("custom")

    def change(self,k,value):
        setattr(self.cfg,"color_"+k,value)
        self.pick("custom")

    def pick(self,key):
        self.cfg.theme=key
        self.presets[key].setChecked(True)
        self.preview()

    def update_hint(self):
        custom=self.custom()
        self.presets["custom"].scheme=custom
        self.presets["custom"].update()
        self.copy_colors.setEnabled(self.cfg.theme!="custom")
        tr=self.tr2
        if self.cfg.theme=="custom" and min(colors.contrast(custom.ink,x) for x in (custom.canvas,custom.rail))<4.55:
            msg=tr("文字与部分背景对比不足。已自动调整对应区域的文字，保留输入的 RGB 值。",
                   "Some text would be hard to read. Local contrast has been adjusted without changing your RGB values.")
        else:
            msg=tr("点色块打开色盘，或输入 RGB（0–255）与十六进制色值。更改任一颜色即切换到自定义。",
                   "Choose a swatch or type RGB (0–255) or hex. Changing any color selects Custom.")
        self.hint.setText(msg)

    def preview(self):
        self.update_hint()
        theme.apply(QApplication.instance(),self.cfg)

    def fill_fonts(self,selected):
        self.family.blockSignals(True)
        self.family.clear()
        self.family.addItem(self.tr2("系统默认","System default")+"  ·  "+fonts.windows_family(),"")
        for family in fonts.imported():
            self.family.addItem(family,family)
        self.family.choose(selected)
        self.family.blockSignals(False)

    def change_font(self):
        self.cfg.font_family=self.family.currentData() or ""
        self.preview()

    def open_font(self):
        source,_=QFileDialog.getOpenFileName(self,self.tr2("导入界面字体","Import a font"),"",
                                             "Fonts (*.ttf *.otf *.ttc *.otc)")
        if not source:
            return
        try:
            selected=fonts.import_font(Path(source))[0]
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"MayonakaVoice",self.tr2("无法载入字体。请使用解压后的字体文件。","Choose an extracted font file.")+"\n"+str(exc))
            return
        self.fill_fonts(selected)
        self.change_font()

    def reset(self):
        self.cfg.font_family=""
        self.family.choose("")
        self.cfg.theme=colors.DEFAULT
        for k in colors.CUSTOM:
            original=getattr(colors.PRESETS[colors.DEFAULT],k)
            setattr(self.cfg,"color_"+k,original)
            self.fields[k].set_value(original)
        self.pick(colors.DEFAULT)

    def validate(self):
        for control in self.fields.values():
            if not control.commit():
                self.owner_dialog.tabs.setCurrentWidget(self)
                self.hint.setText(control.text.toolTip())
                control.text.setFocus()
                control.text.selectAll()
                return False
        return True

    def restore(self):
        theme.apply(QApplication.instance(),self.original)
