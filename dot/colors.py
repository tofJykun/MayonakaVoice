"""Color roles for the voice window, with separate text contrast on both main surfaces."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re


@dataclass(frozen=True)
class Scheme:
    zh: str
    en: str
    canvas: str
    rail: str
    ink: str
    accent: str
    glow: str
    glint: str


PRESETS = {
    "sky": Scheme("晴空", "Sky", "#FFFFFF","#CDE9F9","#172F43","#126C9E","#419AC6","#CAEEFA"),
    "wine": Scheme("夜酿", "Burgundy", "#171317","#481D2C","#F4EBEE","#A94763","#AE415D","#F6C2CB"),
    "chestnut": Scheme("橡实", "Acorn", "#F6E7D9","#754D39","#402B23","#805139","#B07551","#F8D2AE"),
    "lagoon": Scheme("樱梦", "Reverie", "#FDEEF3","#AEE0E8","#173B48","#096D80","#2699AD","#FFD0E2"),
    "slate": Scheme("灰阶", "Windows", "#F3F4F6","#393F48","#24282E","#424D5A","#667382","#D5DFE7"),
}
DEFAULT="sky"
CUSTOM=("canvas","rail","ink")
LIGHT="#FFFFFF"
DARK="#10131A"


def valid(value):
    return isinstance(value,str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}",value))


def rgb(value):
    return tuple(int(value[k:k+2],16) for k in (1,3,5))


def hex_color(values):
    return "#"+"".join(f"{max(0,min(255,round(v))):02X}" for v in values)


def mix(a,b,frac):
    return hex_color(x+(y-x)*frac for x,y in zip(rgb(a),rgb(b)))


@lru_cache(maxsize=4096)
def luminance(value):
    def linear(v):
        x=v/255
        return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4
    return sum(linear(v)*weight for v,weight in zip(rgb(value),(.2126,.7152,.0722)))


def contrast(a,b):
    lo,hi=sorted((luminance(a),luminance(b)))
    return (hi+.05)/(lo+.05)


def best(bg):
    return "#000000" if luminance(bg)>.179 else LIGHT


def legible(fg,bg,target=4.55):
    if contrast(fg,bg)>=target:
        return fg
    extreme=best(bg)
    # Search a continuous lightness ramp and preserve as much of the original hue as possible.
    lo,hi=0.,1.
    for _ in range(10):
        m=(lo+hi)/2
        if contrast(mix(fg,extreme,m),bg)>=target:
            hi=m
        else:
            lo=m
    return mix(fg,extreme,hi)


def surface_ink(ink,bg):
    if contrast(ink,bg)>=4.55:
        return ink
    return legible(mix(best(bg),bg,.065),bg)


def custom_scheme(canvas,rail,ink):
    a,b,t=(x.upper() if valid(x) else getattr(PRESETS[DEFAULT],k) for k,x in zip(CUSTOM,(canvas,rail,ink)))
    point=legible(b,a,3.65)
    return Scheme("自定义","Custom",a,b,t,point,mix(point,b,.42),mix(a,LIGHT,.37))


def scheme(cfg):
    if getattr(cfg,"theme","")=="custom":
        return custom_scheme(*(getattr(cfg,"color_"+k,"") for k in CUSTOM))
    return PRESETS.get(getattr(cfg,"theme",DEFAULT),PRESETS[DEFAULT])


@lru_cache(maxsize=64)
def roles(s):
    a,b=s.canvas,s.rail
    ink=surface_ink(s.ink,a)
    railink=surface_ink(s.ink,b)
    accent=legible(s.accent,a,3.2)
    on=surface_ink(LIGHT,accent)
    if contrast(on,accent)<4.55:
        on=best(accent)
    soft=mix(a,ink,.048)
    raised=mix(a,ink,.024)
    hover=mix(a,ink,.085)
    tinted=mix(a,accent,.116 if luminance(a)>.3 else .23)
    picked=mix(a,accent,.17 if luminance(a)>.3 else .33)
    disabled=mix(a,ink,.12)
    railhover=mix(b,railink,.09)
    sel=mix(b,railink,.155)
    railfield=mix(b,LIGHT,.65 if luminance(b)>.3 else .08)
    railbutton=mix(b,LIGHT,.73 if luminance(b)>.3 else .16)
    railpressed=mix(railbutton,railink,.06)
    dark=luminance(a)<.27
    dangerbg=mix(a,"#B43A58",.22 if dark else .12)
    okbg=mix(a,"#258465",.17 if dark else .09)
    warningbg=mix(a,"#DC984C",.16 if dark else .115)
    return dict(canvas=a,rail=b,ink=ink,railink=railink,
        muted=legible(mix(a,ink,.68),a,5.4),
        field=legible(mix(a,ink,.84),a,6.1),
        panelink=surface_ink(ink,soft),
        railmuted=legible(mix(b,railink,.74),b,5.3),
        border=mix(a,ink,.18),line=mix(a,ink,.115),railborder=mix(b,railink,.155),
        focus=legible(accent,a,3.2),accent=accent,on=on,
        over=legible(mix(accent,best(on),.11),on,4.6),
        down=legible(mix(accent,best(on),.19),on,4.6),
        idle=disabled,idleink=legible(mix(a,ink,.60),disabled,4.55),
        dangerbg=dangerbg,danger=legible("#B83A5B" if not dark else "#FCA3B8",dangerbg,5.1),
        goodbg=okbg,good=legible("#176B51" if not dark else "#85DDB9",okbg,5.1),
        warnbg=warningbg,warn=legible("#774821" if not dark else "#F5D1A0",warningbg,5.1),
        soft=soft,raised=raised,hover=hover,tint=tinted,picked=picked,
        accentink=legible(accent,tinted,5.4),link=legible(accent,a,5.6),
        pickedink=legible(accent,picked,6.1 if dark else 5.05),
        railhover=railhover,railsel=sel,railselink=legible(railink,sel,5.5),
        railfield=railfield,railfieldink=surface_ink(railink,railfield),
        railhint=legible(mix(railfield,railink,.68),railfield,4.85),
        railbutton=railbutton,railpressed=railpressed,
        railbuttonink=legible(accent if luminance(b)>.33 else railink,railbutton,5.6),
        switch=legible(mix(a,ink,.36),a,3.15),railswitch=legible(mix(b,railink,.45),b,3.15),
        railswitchon=legible(accent,b,3.2),handle=mix(a,ink,.34),
        glow=s.glow,glint=s.glint,tooltip=ink,tooltipink=surface_ink(a,ink))


_current=PRESETS[DEFAULT]


def use(s):
    global _current
    _current=s


def current():
    return _current


def color(key):
    return roles(_current)[key]
