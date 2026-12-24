"""Starter characters for kdenlive-autocut: a presenter and a helper monitor, flat SVG."""
import sys
from pathlib import Path
out = Path(sys.argv[1])
INK = "#1F2430"; SKIN = "#D9A07A"; HAIR = "#4A3426"
S = f'stroke="{INK}" stroke-width="7" stroke-linejoin="round" stroke-linecap="round"'
PRESENTER = {"orange": ("#E07A3F", "#3D4451"), "teal": ("#2A9D8F", "#34404F"), "violet": ("#7B5EA7", "#2F3A48")}
HELPER = {"slate": "#6C7A8C", "yellow": "#E9C46A", "rose": "#E58FA8"}

def arm(points, top):
    d = "M" + " L".join(f"{x},{y}" for x, y in points)
    return (f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="44" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="{d}" fill="none" stroke="{top}" stroke-width="30" stroke-linecap="round" stroke-linejoin="round"/>')

def hand(x, y, thumb=False):
    h = f'<circle cx="{x}" cy="{y}" r="20" fill="{SKIN}" {S}/>'
    if thumb:  # a fist seen from the side, finger curls showing, thumb up and leaning back
        h = (f'<path d="M{x-22},{y-14} q-6,-34 6,-44 q10,-6 14,6 l2,22" fill="{SKIN}" {S}/>'
             f'<rect x="{x-26}" y="{y-18}" width="52" height="46" rx="14" fill="{SKIN}" {S}/>'
             f'<path d="M{x+4},{y-6} h18 M{x+4},{y+6} h18 M{x+4},{y+18} h16" fill="none" stroke="{INK}" stroke-width="5" stroke-linecap="round"/>')
    return h

MOUTH = {"": f'<path d="M178,245 q22,20 44,0" fill="none" {S}/>',  # closed, a smile
         "mid": f'<ellipse cx="200" cy="250" rx="17" ry="9" fill="#7B2D2D" {S}/>',  # talking: half open
         "open": f'<ellipse cx="200" cy="252" rx="15" ry="17" fill="#7B2D2D" {S}/>'}  # and wide open

def presenter(hoodie, pants, pose, mouth=""):
    p = [f'<ellipse cx="200" cy="790" rx="120" ry="10" fill="#000" opacity="0.12"/>']
    # legs and shoes
    p += [f'<path d="M150,560 L145,760 L195,760 L200,600 L205,760 L255,760 L250,560 Z" fill="{pants}" {S}/>',
          f'<path d="M135,760 h65 v22 h-75 q0,-22 10,-22 Z" fill="{INK}"/>',
          f'<path d="M200,760 h65 q10,0 10,22 h-75 Z" fill="{INK}"/>']
    left = arm([(130, 330), (110, 450), (118, 540)], hoodie) + hand(118, 545)
    right = {"idle": arm([(270, 330), (290, 450), (282, 540)], hoodie) + hand(282, 545),
             "wave": arm([(270, 330), (340, 260), (350, 150)], hoodie) + hand(350, 140),
             "point": arm([(270, 330), (360, 330), (395, 315)], hoodie) +
                      f'<circle cx="400" cy="314" r="18" fill="{SKIN}" {S}/><rect x="402" y="306" width="36" height="14" rx="7" fill="{SKIN}" {S}/>',
             "thumb": arm([(270, 330), (300, 450), (235, 420)], hoodie) + hand(232, 420, thumb=True)}[pose]
    # body: hoodie with pocket and strings
    body = (f'<path d="M135,320 Q200,295 265,320 L272,575 Q200,590 128,575 Z" fill="{hoodie}" {S}/>'
            f'<path d="M160,480 h80 l12,60 h-104 Z" fill="none" {S} opacity="0.55"/>'
            f'<path d="M185,330 v55 M215,330 v55" {S}/>')
    head = (f'<rect x="180" y="270" width="40" height="40" fill="{SKIN}" {S}/>'
            f'<ellipse cx="200" cy="200" rx="78" ry="88" fill="{SKIN}" {S}/>'
            f'<path d="M122,200 Q118,105 200,104 Q285,104 279,195 Q262,150 230,145 Q190,168 140,160 Q126,175 122,200 Z" fill="{HAIR}" {S}/>'
            f'<circle cx="172" cy="210" r="9" fill="{INK}"/><circle cx="228" cy="210" r="9" fill="{INK}"/>'
            f'<path d="M160,186 q12,-8 24,0 M216,186 q12,-8 24,0" fill="none" {S}/>'
            + MOUTH[mouth] +
            f'<circle cx="152" cy="236" r="10" fill="#E8826A" opacity="0.45"/><circle cx="248" cy="236" r="10" fill="#E8826A" opacity="0.45"/>')
    behind = left if pose != "thumb" else left
    return "".join(p) + behind + body + right + head if pose in ("thumb",) else "".join(p) + behind + right + body + head

def helper(colour, pose):
    p = [f'<ellipse cx="200" cy="390" rx="90" ry="9" fill="#000" opacity="0.12"/>']
    arms = {"plain": [[(95, 200), (60, 250), (62, 290)], [(305, 200), (340, 250), (338, 290)]],
            "wave": [[(95, 200), (60, 250), (62, 290)], [(305, 200), (350, 150), (352, 95)]],
            "up": [[(95, 200), (50, 150), (48, 95)], [(305, 200), (350, 150), (352, 95)]]}[pose]
    for a in arms:
        d = "M" + " L".join(f"{x},{y}" for x, y in a)
        p.append(f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/>')
        p.append(f'<circle cx="{a[-1][0]}" cy="{a[-1][1]}" r="16" fill="{colour}" {S}/>')
    p += [f'<path d="M170,300 h60 l15,60 h-90 Z" fill="{colour}" {S}/>',
          f'<rect x="120" y="358" width="160" height="22" rx="10" fill="{colour}" {S}/>',
          f'<rect x="90" y="110" width="220" height="200" rx="34" fill="{colour}" {S}/>',
          f'<rect x="115" y="135" width="170" height="130" rx="18" fill="#1E2A3A" {S}/>',
          f'<circle cx="170" cy="195" r="12" fill="#8EF0C8"/><circle cx="230" cy="195" r="12" fill="#8EF0C8"/>',
          f'<path d="M180,228 q20,14 40,0" fill="none" stroke="#8EF0C8" stroke-width="7" stroke-linecap="round"/>',
          f'<circle cx="275" cy="287" r="7" fill="{INK}"/><rect x="125" y="282" width="40" height="10" rx="5" fill="{INK}" opacity="0.6"/>']
    return "".join(p)

def svg(body, w, h):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 60 {w} {h}" width="{w*2}" height="{h*2}">{body}</svg>'

for name, (hoodie, pants) in PRESENTER.items():
    for pose in ("wave", "idle", "point", "thumb"):
        for mouth in MOUTH:  # presenter-<scheme>-<pose>.png, and -mid and -open for talking
            (out / f"presenter-{name}-{pose}{'-' + mouth if mouth else ''}.svg").write_text(
                svg(presenter(hoodie, pants, pose, mouth), 480, 750))
for name, colour in HELPER.items():
    for pose in ("plain", "wave", "up"):
        (out / f"helper-{name}-{pose}.svg").write_text(svg(helper(colour, pose), 440, 350))
