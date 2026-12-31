"""Small vector controls and an audio-reactive, procedurally shaded glass sphere."""
from __future__ import annotations
import math
from functools import lru_cache
from time import perf_counter

import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF, QSize, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QPushButton, QLabel
from . import colors


INK = "#1d2335"
MUTED = "#72788d"
PRIMARY = "#6354de"

PATHS = {
    "mic": '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6"/>',
    "plus": '<path d="M5 12h14M12 5v14"/>',
    "search": '<circle cx="10.7" cy="10.7" r="6.9"/><path d="m16 16 5 5"/>',
    "turn": '<path d="M4 15V8a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v6a4 4 0 0 1-4 4h-6l-5.5 3v-4.2A4 4 0 0 1 4 15Z"/>',
    "refresh": '<path d="M3.6 9a8.6 8.6 0 0 1 14.6-3.3L21 9m0-5v5h-5M20.4 15a8.6 8.6 0 0 1-14.6 3.3L3 15m0 5v-5h5"/>',
    "sliders": '<path d="M3 6h4m4 0h10M3 12h10m4 0h4M3 18h2m4 0h12"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="7" cy="18" r="2"/>',
    "speaker": '<path d="M11 4 5 9H2v6h3l6 5zM15 8a6 6 0 0 1 0 8M18 5a10 10 0 0 1 0 14"/>',
    "mute": '<path d="M11 4 5 9H2v6h3l6 5zM16 9l6 6m-6 0 6-6"/>',
    "play": '<path d="m8 5 11 7-11 7Z" fill="currentColor"/>',
    "pause": '<path d="M8 5v14M16 5v14" stroke-width="3"/>',
    "stop": '<rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor"/>',
    "arrow": '<path d="M12 20V4m-7 7 7-7 7 7" stroke-width="2.3"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "check": '<path d="m4 12 5 5L20 6"/>',
    "close": '<path d="m6 6 12 12M6 18 18 6"/>',
    "copy": '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9a1 1 0 0 0 1 1h1"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.3M3 12h.3M3 18h.3"/>',
    "wave": '<path d="M3 10v4m4.5-8v12M12 3v18m4.5-14v10M21 9v6" stroke-width="2.2"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c-5 5-5 13 0 18m0-18c5 5 5 13 0 18"/>',
    "panel": '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>',
    "keyboard": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.2m3.6 0h.2m3.8 0h.2m3.8 0h.2M6 12h.2m3.6 0h.2m3.8 0h.2m3.8 0h.2M8 15h8"/>',
    "link": '<path d="m9 15 6-6M7 11l-2 2a4.3 4.3 0 0 0 6 6l2-2m4-4 2-2a4.3 4.3 0 0 0-6-6l-2 2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "lock": '<rect x="4" y="10" width="16" height="11" rx="3"/><path d="M7 10V7a5 5 0 0 1 10 0v3M12 14v3"/>',
    "chevron": '<path d="m9 5 7 7-7 7"/>',
    "folder": '<path d="M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
}


def icon(name, color=MUTED, size=20):
    if color in (PRIMARY,MUTED,INK,"#9c9eb5","#9297aa","#aab0c2","#666e85","#888da3","#8d94a7","#b33e5b","#ffffff"):
        key={PRIMARY:"link",INK:"ink","#ffffff":"on","#b33e5b":"danger","#888da3":"railmuted",
             "#8d94a7":"railhint","#666e85":"railmuted"}.get(color,"muted")
        color=colors.color(key)
    if name=="arrow":
        return _send_icon(name,color,size,colors.color("idleink"))
    return _paint_icon(name,color,size)


@lru_cache(maxsize=24)
def _send_icon(name,color,size,disabled):
    result=QIcon(_paint_icon(name,color,size))
    result.addPixmap(_paint_icon(name,disabled,size).pixmap(size*3,size*3),QIcon.Disabled)
    return result


@lru_cache(maxsize=256)
def _paint_icon(name,color,size):
    raw = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
           f'fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
           + PATHS[name].replace("currentColor", color) + "</svg>")
    canvas = QPixmap(size*3, size*3)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    QSvgRenderer(raw.encode()).render(p)
    p.end()
    canvas.setDevicePixelRatio(3)
    return QIcon(canvas)


class VoiceButton(QPushButton):
    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        color = PRIMARY if self.isEnabled() else "#aab0c2"
        icon("down", color, 15).paint(p, self.width()-26, (self.height()-16)//2, 16, 16)
        p.end()


def button(name, text="", color=MUTED, size=18, style="plain"):
    b = VoiceButton(text) if style == "chip" else QPushButton(text)
    b.setObjectName(style)
    if name:
        b._icon_params=(name,color,size)
        b.setIcon(icon(name, color, size))
        b.setIconSize(QSize(size, size))
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    return b


def label(text="", style=""):
    w = QLabel(text)
    w.setObjectName(style)
    w.setTextFormat(Qt.PlainText)
    return w


def logo(size=128):
    canvas = QPixmap(size, size)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size/100., size/100.)
    g = QLinearGradient(12, 6, 90, 96)
    g.setColorAt(0, QColor(colors.color("glow")))
    g.setColorAt(.58, QColor(colors.color("accent")))
    g.setColorAt(1, QColor(colors.mix(colors.color("accent"),"#151825",.26)))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(2, 2, 96, 96), 30, 30)
    wave=colors.legible("#FFFFFF",colors.color("accent"),4.6)
    if colors.luminance(colors.color("accent"))>.42:
        wave=colors.legible("#173C39",colors.color("accent"),5.)
    p.setPen(QPen(QColor(wave), 7.2, Qt.SolidLine, Qt.RoundCap))
    for x, h in [(22, 12), (36, 33), (50, 52), (64, 27), (78, 9)]:
        p.drawLine(QPointF(x, 50-h/2), QPointF(x, 50+h/2))
    p.end()
    return canvas


def orb_image(size=540):
    return _orb(size,colors.current())


@lru_cache(maxsize=6)
def _orb(size,scheme):
    """Shade a translucent sphere from analytical normals and layered caustic bands."""
    a = np.linspace(-1.014, 1.014, size, dtype=np.float32)
    x, y = np.meshgrid(a, a)
    r = np.hypot(x, y)
    z = np.sqrt(np.clip(1.-r*r, 0, 1))
    hue = np.empty((size, size, 3), dtype=np.float32)
    hue[:] = (106, 99, 233)

    def tint(color, w):
        v = np.clip(w, 0., 1.)[..., None]
        hue[:] += (np.asarray(color, np.float32) - hue) * v

    def glow(cx, cy, rx, ry):
        return np.exp(-((x-cx)/rx)**2 - ((y-cy)/ry)**2)

    tint((146, 196, 255), glow(-.45, -.6, .9, .66))
    tint((242, 198, 255), glow(.56, -.68, .75, .7))
    tint((85, 43, 191), glow(.34, .52, .87, .9))
    tint((53, 103, 244), glow(-.54, .25, .78, .52))
    tint((173, 239, 255), glow(-.64, -.03, .6, .44))
    tint((240, 151, 239), glow(.7, .35, .62, .8) * .81)
    u = x * (1.08 + .36 * (1-z)) - .16 * y
    v = y * (1. + .55*(1-z)) + .22 * x
    for i, (base, phase, c1, c2, width) in enumerate([
        (-.20, -1.2, (159,231,255), (116,102,247), .37),
        (.04, .75, (249,225,255), (181,113,246), .42),
        (.30, 1.8, (125,213,255), (108,76,231), .36),
    ]):
        wave = base + .23*np.sin(2.5*u+phase) + .10*np.cos(3.8*u-phase+v) + .1*u*u
        d = v - wave
        mask = np.clip(.48 + .48*z, 0, 1)
        tint(c2, np.exp(-((d-.15)/width)**2)*.78*mask)
        tint(c1, np.exp(-((d+.04)/(.12+.075*z))**2)*.68*mask)
        for k in range(12):
            dist = d + .023*k + .07 * np.sin(2.75*u + .11*k + phase) * k / 11.
            shine = np.exp(-np.square(dist/(.0045+.0015*(1-z))))
            tint((250, 251, 255), shine*mask*(.11+.13*np.cos(k*.17))*(.5+.5*z))
    tint((37,51,188), glow(.0, .85, .75, .36)*.48)
    tint((159,224,255), glow(-.38, .81, .58, .25)*.78)
    tint((250,218,255), glow(.66, .40, .37, .59)*.47)
    tint((255,255,255), (1-z)**3 * .80)
    tint((255,255,255), glow(-.35, -.68, .47, .29)*.57)
    tint((254,248,255), np.exp(-np.square((r-.973)/.013))*.40)
    # Map illumination to the scheme's own reflected light and shadow. Preserve
    # small highlight bands and the lateral shift in hue of the glass surface.
    luma=(hue @ np.array([.30,.48,.22],np.float32))/255
    warm=np.clip((hue[:,:,0]-hue[:,:,1]+16)/94.,0.,1.)[...,None]
    point=np.array(colors.rgb(scheme.glow),np.float32)
    fill=np.array(colors.rgb(scheme.glint),np.float32)
    ink=np.array(colors.rgb(scheme.accent),np.float32)*.56
    midpoint=point*(1.-warm*.27)+fill*warm*.27
    lo=np.clip((luma-.24)/.39,0.,1.)[...,None]
    hi=np.clip((luma-.57)/.36,0.,1.)[...,None]
    hue=ink*(1.-lo)+midpoint*lo
    hue=hue*(1.-hi)+((1.-warm)*(.36*point+163.2)+warm*fill)*hi
    tint((255,255,255),np.clip((luma-.78)*4.45,0.,.95))
    if scheme==colors.PRESETS["wine"]:
        tint(colors.rgb(scheme.canvas),np.clip((r-.90)/.085,0.,1.)*.12)
    rng = np.random.default_rng(21)
    hue += rng.standard_normal((size, size, 1), dtype=np.float32)*1.35
    pixels = np.empty((size,size,4), dtype=np.uint8)
    pixels[:, :, :3] = np.clip(hue, 0, 255).astype(np.uint8)
    pixels[:, :, 3] = np.clip((1-r)*size+.5, 0, 1)*255
    return QImage(pixels.data, size, size, size*4, QImage.Format_RGBA8888).copy()


class Orb(QWidget):
    clicked = Signal()

    def __init__(self, compact=False):
        super().__init__()
        self.compact = compact
        self.setFixedSize(56, 56) if compact else self.setFixedSize(338, 264)
        self.setCursor(Qt.PointingHandCursor)
        self.level, self.target = 0., 0.
        self.phase = "idle"
        self.pix = QPixmap.fromImage(orb_image())
        self.ticker = QTimer(self)
        self.ticker.timeout.connect(self._tick)

    def set_phase(self, phase):
        self.phase = phase
        self.target = 0.
        self.sync_timer()

    def sync_timer(self):
        if self.isVisible() and not self.window().isMinimized() and self.phase not in ("idle","error"):
            self.ticker.start(38)
        else:
            self.ticker.stop()
            self.level = 0.
        self.update()

    def showEvent(self, event):
        self.sync_timer()
        super().showEvent(event)

    def hideEvent(self, event):
        self.ticker.stop()
        super().hideEvent(event)

    def _tick(self):
        if not self.isVisible() or self.window().isMinimized():
            self.ticker.stop()
            return
        self.level += .36 * (self.target-self.level)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.translate(self.width()/2., self.height()/2.)
        phase = self.phase
        t = 0. if phase in ("idle","error") else perf_counter()
        listening = phase in ("listening", "hold")
        speaking = phase == "speaking"
        activity = (.32 + .30 * math.sin(6*t)**2) if speaking else self.level if listening else 0.
        radius = (21. if self.compact else 91.) * (1+.013*math.sin(t*1.65) + .085*activity)
        if not self.compact:
            p.save()
            p.scale(1.18, .91)
            glow = QRadialGradient(0, 10, radius*1.56)
            for pos, alpha in [(0,105), (.56,74), (.8,29), (1,0)]:
                intensity=.92 if colors.current()==colors.PRESETS["lagoon"] else 1.
                glow.setColorAt(pos,QColor(*colors.rgb(colors.color("glow")),round(alpha*intensity)))
            p.setBrush(glow)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(0.,10.),radius*1.6,radius*1.6)
            p.restore()
            if listening or speaking:
                for k in range(3):
                    frac = ((t*.51 + k/3.)%1.)
                    rr = radius + 3 + frac*(24+12*activity)
                    p.setPen(QPen(QColor(*colors.rgb(colors.color("glow")),round((1-frac)*90)), 1.3))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(QPointF(0.,0.),rr,rr)
        p.rotate((t*38)%360 if phase in ("thinking","warming","recognizing","synth") else 4.5*math.sin(t*.62))
        rect = QRectF(-radius, -radius, radius*2, radius*2)
        p.drawPixmap(rect, self.pix, QRectF(self.pix.rect()))
        p.end()


def recolor(window):
    """Also refresh rendered pixmaps; application stylesheets cannot tint cached SVGs."""
    window.setWindowIcon(QIcon(logo(192)))
    for orb in window.findChildren(Orb):
        orb.pix=QPixmap.fromImage(orb_image())
        orb.update()
    for control in window.findChildren(QPushButton):
        args=getattr(control,"_icon_params",None)
        if not args:
            continue
        name,hue,size=args
        if window.rail.isAncestorOf(control):
            role="railbuttonink" if control.objectName()=="new" else "railmuted"
            control.setIcon(_paint_icon(name,colors.color(role),size))
        else:
            control.setIcon(icon(name,hue,size))
    for item in window.findChildren(QLabel):
        ref=item.property("artwork")
        if ref in ("logo","avatar"):
            size=34 if ref=="logo" else 29
            item.setPixmap(logo(128).scaled(size,size,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        elif ref in ("keyboard","search"):
            size=19 if ref=="keyboard" else 15
            item.setPixmap(_paint_icon(ref,colors.color("railhint" if ref=="search" else "muted"),size).pixmap(size,size))
    for i in range(window.sessions.count()):
        item = window.sessions.item(i)
        item.setIcon(_paint_icon("turn" if item.flags() & Qt.ItemIsEnabled else "lock", colors.color("railmuted"),16))
    window.update_controls()
    for message in window.messages:
        message.set_width(window.chat.viewport().width())
