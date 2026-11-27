"""TikTok montage engine: renders a vertical video from SOURCE + a JSON edit plan.
usage: python3 render.py SOURCE OUT.mp4 PLAN.json SFX_DIR
See ../references/plan-format.md for the plan format."""
import subprocess, sys, math, os, wave, json
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SRC, OUT = sys.argv[1], sys.argv[2]
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "fonts") + "/"
W, H, FPS = 1080, 1920, 30000 / 1001
# Palette (the user's words): white, light violet, light yellow. PLUM is only the dark-violet plate behind text.
CREAM, WHITE, LAV, PLUM = (0xF6, 0xDC, 0x93), (255, 255, 255), (0xC4, 0xB5, 0xFD), (0x1E, 0x12, 0x38)
RED, GREEN = CREAM, LAV   # legacy names used by older icons/plans: mapped into the palette
PLAN = json.load(open(sys.argv[3], encoding="utf-8"))
SFXDIR = sys.argv[4]
CTA = [tuple(z) for z in PLAN.get("cta", [])]
ANCHOR = tuple(PLAN.get("anchor", [540, 690]))
SS = 2  # supersampling

UB = lambda s: ImageFont.truetype(FONTS + "Unbounded-Bold.ttf", s)
MR = lambda s: ImageFont.truetype(FONTS + "Manrope-Regular.ttf", s)


def in_cta(t):
    return any(a <= t < b for a, b in CTA)


# ---------------------------------------------------------------- drawing helpers
def shadowed(img, blur=10, alpha=0.7, off=(3, 5)):
    pad = blur * 3
    big = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    big.paste(img, (pad, pad), img)
    sh = Image.new("RGBA", big.size, (0, 0, 0, 0))
    sh.putalpha(big.split()[3].point(lambda v: int(v * alpha)))
    sh = sh.filter(ImageFilter.GaussianBlur(blur)).transform(big.size, Image.AFFINE, (1, 0, -off[0], 0, 1, -off[1]))
    return Image.alpha_composite(sh, big)


def text_img(lines, align="left"):
    """lines: [(text, font, color)] -> RGBA with shadow"""
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    boxes = [d0.textbbox((0, 0), t, font=f) for t, f, _ in lines]
    wmax = max(b[2] for b in boxes) + 8
    hs = [b[3] for b in boxes]
    img = Image.new("RGBA", (wmax, sum(hs) + 8 * len(lines)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img); y = 0
    for (t, f, c), b, h in zip(lines, boxes, hs):
        x = 0 if align == "left" else (wmax - b[2]) // 2
        d.text((x, y), t, font=f, fill=c + (255,)); y += h + 8
    return shadowed(img)


def fit_font(d, text, make_font, size, maxw, maxh=None):
    """largest font (<= size) whose bbox fits maxw x maxh; returns (font, bbox)"""
    while True:
        f = make_font(int(size)); b = d.multiline_textbbox((0, 0), text, font=f, align="center", spacing=int(size * 0.12))
        if (b[2] - b[0] <= maxw and (maxh is None or b[3] - b[1] <= maxh)) or size <= 10:
            return f, b, int(size * 0.12)
        size *= 0.94


def draw_centered(d, text, make_font, size, cx, cy, maxw, maxh, fill):
    f, b, sp = fit_font(d, text, make_font, size, maxw, maxh)
    d.multiline_text((cx - (b[0] + b[2]) / 2, cy - (b[1] + b[3]) / 2), text, font=f, fill=fill, align="center", spacing=sp)


def card(draw_icon, caption, w=280, h=300, border=LAV):
    """Rounded plum card with an icon (drawn at SS scale) and caption."""
    big = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), 40 * SS, fill=PLUM + (230,), outline=border + (255,), width=4 * SS)
    icon_h = (h - 70) * SS if caption else h * SS
    draw_icon(d, big, (0, 0, w * SS, icon_h))
    if caption:
        draw_centered(d, caption, MR, 34 * SS, w * SS / 2, icon_h + 30 * SS, (w - 32) * SS, 52 * SS, WHITE + (255,))
    return shadowed(big.resize((w, h), Image.LANCZOS), blur=14, alpha=0.55)


def star(cx, cy, r1, r2, n=5, rot=-90):
    pts = []
    for i in range(2 * n):
        r = r1 if i % 2 == 0 else r2
        a = math.radians(rot + i * 180 / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def C(box):
    x0, y0, x1, y1 = box
    return (x0 + x1) / 2, (y0 + y1) / 2, min(x1 - x0, y1 - y0)


# ---------------------------------------------------------------- icons (draw(d, img, box))
def ic_medal(label):
    def f(d, img, box):
        cx, cy, s = C(box); cy += s * 0.08; r = s * 0.27
        d.polygon([(cx - r * .9, cy - r * 2.1), (cx - r * .2, cy - r * 2.1), (cx + r * .25, cy - r * .5), (cx - r * .35, cy - r * .5)], fill=LAV)
        d.polygon([(cx + r * .9, cy - r * 2.1), (cx + r * .2, cy - r * 2.1), (cx - r * .25, cy - r * .5), (cx + r * .35, cy - r * .5)], fill=(0x7A, 0x66, 0xE0))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=CREAM, outline=(0xC9, 0xA8, 0x55), width=int(s * .03))
        d.polygon(star(cx, cy, r * .62, r * .27), fill=PLUM)
        if label:
            fb = UB(int(s * .1)); b = d.textbbox((0, 0), label, font=fb)
            d.text((cx - b[2] / 2, cy + r * 1.08), label, font=fb, fill=CREAM)
    return f


def ic_target(d, img, box):
    cx, cy, s = C(box); cy += s * .03
    for k, col in enumerate([CREAM, PLUM, CREAM, LAV]):
        r = s * .36 * (1 - k * .24)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
    w = int(s * .035)
    d.line((cx, cy, cx + s * .38, cy - s * .38), fill=WHITE, width=w)
    ex, ey = cx + s * .38, cy - s * .38
    d.polygon([(ex, ey), (ex + s * .1, ey - s * .02), (ex + s * .02, ey + s * .1)], fill=RED)
    d.polygon([(ex - s * .02, ey - s * .1), (ex + s * .02, ey - s * .02), (ex - s * .06, ey - s * .02)], fill=RED)


def ic_uni(d, img, box):
    cx, cy, s = C(box); top = cy - s * .33; base = cy + s * .3; hw = s * .38
    d.polygon([(cx, top), (cx - hw, top + s * .2), (cx + hw, top + s * .2)], fill=CREAM)
    d.rectangle((cx - hw, base - s * .06, cx + hw, base), fill=CREAM)
    d.rectangle((cx - hw * .9, top + s * .22, cx + hw * .9, top + s * .27), fill=CREAM)
    for i in range(4):
        x = cx - hw * .7 + i * hw * .466
        d.rectangle((x - s * .035, top + s * .3, x + s * .035, base - s * .08), fill=LAV)
    d.polygon(star(cx, top + s * .12, s * .045, s * .02), fill=PLUM)
    for sx, sy in [(-.43, -.33), (.42, -.22)]:
        d.polygon(star(cx + s * sx, cy + s * sy, s * .05, s * .015, 4), fill=WHITE)


def ic_medals_strike(p):
    def f(d, img, box):
        cx, cy, s = C(box)
        for i in range(3):
            x = cx + (i - 1) * s * .3; r = s * .12
            d.ellipse((x - r, cy - r, x + r, cy + r), fill=CREAM)
            d.polygon(star(x, cy, r * .6, r * .26), fill=PLUM)
        if p > 0:
            x0, x1 = cx - s * .45, cx - s * .45 + s * .9 * p
            d.line((x0, cy + s * .12, x1, cy + s * .12 - s * .24 * p), fill=RED, width=int(s * .05))
    return f


_IMG_CACHE = {}


def ic_image(path):
    """a picture (portrait, book cover, diploma...) fitted into the card with rounded corners"""
    def f(d, img, box):
        if path not in _IMG_CACHE:
            _IMG_CACHE[path] = Image.open(path).convert("RGB")
        src = _IMG_CACHE[path]
        x0, y0, x1, y1 = box; pad = 18 * SS; bw, bh = (x1 - x0) - 2 * pad, (y1 - y0) - 2 * pad
        sc = min(bw / src.width, bh / src.height); nw, nh = int(src.width * sc), int(src.height * sc)
        im = src.resize((nw, nh), Image.LANCZOS).convert("RGBA")
        m = Image.new("L", (nw, nh), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, nw - 1, nh - 1), 18 * SS, fill=255)
        im.putalpha(m); img.paste(im, (int(x0 + pad + (bw - nw) / 2), int(y0 + pad + (bh - nh) / 2)), im)
    return f


def ic_bigtext(txt, col=CREAM, size=.34):
    def f(d, img, box):
        cx, cy, s = C(box)
        draw_centered(d, txt, UB, s * size, cx, cy, (box[2] - box[0]) * 0.84, (box[3] - box[1]) * 0.8, col)
    return f


def ic_book_speed(ph):
    def f(d, img, box):
        cx, cy, s = C(box); cx += s * .08
        for i in range(4):  # speed lines
            y = cy - s * .2 + i * s * .13; x = cx - s * .45 - ((ph * 3 + i * .37) % 1) * s * .12
            d.line((x - s * .2, y, x, y), fill=LAV, width=int(s * .03))
        bw, bh = s * .26, s * .34
        d.polygon([(cx, cy - bh / 2 + s * .03), (cx - bw, cy - bh / 2), (cx - bw, cy + bh / 2), (cx, cy + bh / 2 + s * .03)], fill=CREAM)
        d.polygon([(cx, cy - bh / 2 + s * .03), (cx + bw, cy - bh / 2), (cx + bw, cy + bh / 2), (cx, cy + bh / 2 + s * .03)], fill=WHITE)
        for i in range(4):
            y = cy - bh / 2 + s * .08 + i * s * .065
            d.line((cx - bw * .8, y, cx - bw * .15, y + s * .01), fill=PLUM, width=int(s * .012))
            d.line((cx + bw * .15, y + s * .01, cx + bw * .8, y), fill=PLUM, width=int(s * .012))
    return f


def ic_books(k):
    cols = [CREAM, LAV, RED, WHITE, GREEN, CREAM]
    def f(d, img, box):
        cx, cy, s = C(box); y = cy + s * .38
        for i in range(k):
            bw = s * (.62 - (i % 3) * .06); bh = s * .1; dx = s * (.04 if i % 2 else -.04)
            d.rounded_rectangle((cx - bw / 2 + dx, y - bh, cx + bw / 2 + dx, y), int(s * .015), fill=cols[i], outline=PLUM, width=int(s * .01))
            d.line((cx - bw / 2 + dx + s * .05, y - bh / 2, cx - bw / 2 + dx + s * .15, y - bh / 2), fill=PLUM, width=int(s * .01))
            y -= bh
    return f


def ic_clock(ang):
    def f(d, img, box):
        cx, cy, s = C(box); r = s * .36
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=CREAM, outline=LAV, width=int(s * .04))
        for i in range(12):
            a = math.radians(i * 30); r0 = r * (.78 if i % 3 else .7)
            d.line((cx + r0 * math.cos(a), cy + r0 * math.sin(a), cx + r * .9 * math.cos(a), cy + r * .9 * math.sin(a)), fill=PLUM, width=int(s * .015))
        a = math.radians(ang - 90)
        d.line((cx, cy, cx + r * .75 * math.cos(a), cy + r * .75 * math.sin(a)), fill=RED, width=int(s * .03))
        a2 = math.radians(ang / 12 - 90)
        d.line((cx, cy, cx + r * .5 * math.cos(a2), cy + r * .5 * math.sin(a2)), fill=PLUM, width=int(s * .04))
        d.ellipse((cx - s * .03, cy - s * .03, cx + s * .03, cy + s * .03), fill=PLUM)
    return f


def ic_battery(level, charging):
    def f(d, img, box):
        cx, cy, s = C(box); bw, bh = s * .62, s * .34; x0, y0 = cx - bw / 2 - s * .03, cy - bh / 2
        d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), int(s * .05), outline=WHITE, width=int(s * .035))
        d.rounded_rectangle((x0 + bw, cy - bh * .2, x0 + bw + s * .06, cy + bh * .2), int(s * .02), fill=WHITE)
        col = GREEN if level > .55 else CREAM if level > .25 else RED
        pad = s * .045
        if level > 0.02:
            d.rounded_rectangle((x0 + pad, y0 + pad, x0 + pad + (bw - 2 * pad) * level, y0 + bh - pad), int(s * .025), fill=col)
        if charging:
            d.polygon([(cx + s * .03, cy - bh * .45), (cx - s * .08, cy + s * .02), (cx, cy + s * .02), (cx - s * .04, cy + bh * .45), (cx + s * .09, cy - s * .03), (cx + s * .01, cy - s * .03)], fill=PLUM)
    return f


def ic_pause(d, img, box):
    cx, cy, s = C(box); r = s * .34
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=LAV)
    for dx in (-1, 1):
        d.rounded_rectangle((cx + dx * s * .09 - s * .05, cy - s * .15, cx + dx * s * .09 + s * .05, cy + s * .15), int(s * .02), fill=WHITE)


def ic_quote(p):
    def f(d, img, box):
        cx, cy, s = C(box); fb = UB(int(s * .42))
        d.text((cx - s * .44, cy - s * .32), "«", font=fb, fill=CREAM)
        d.text((cx + s * .1, cy - s * .32), "»", font=fb, fill=CREAM)
        n = int(p * 3.99)
        for i in range(n):
            r = s * .035; x = cx - s * .1 + i * s * .1
            d.ellipse((x - r, cy - r, x + r, cy + r), fill=WHITE)
    return f


def ic_buoy(ang):
    def f(d, img, box):
        cx, cy, s = C(box); r = s * .38; ri = r * .52
        for i in range(8):
            d.pieslice((cx - r, cy - r, cx + r, cy + r), ang + i * 45, ang + (i + 1) * 45, fill=RED if i % 2 == 0 else WHITE)
        d.ellipse((cx - ri, cy - ri, cx + ri, cy + ri), fill=PLUM)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=PLUM, width=int(s * .012))
    return f


PLAIN = PLAN.get("style", "plate") == "plain"   # "plain": no plates anywhere, text + soft shadow only (user's v3 brief)


def plain_text(text, col, size=64, maxw=760, font="UB", align="center", shadow=(14, 0.75, (3, 6))):
    """text only, no plate: auto-fitted to maxw, soft black shadow for legibility"""
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    f, b, sp = fit_font(d0, text, MR if font == "MR" else UB, size * SS, maxw * SS)
    pad = 8 * SS
    img = Image.new("RGBA", (b[2] - b[0] + 2 * pad, b[3] - b[1] + 2 * pad), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.multiline_text((pad - b[0], pad - b[1]), text, font=f, fill=col + (255,), align=align, spacing=sp)
    img = img.resize((img.width // SS, img.height // SS), Image.LANCZOS)
    return shadowed(img, blur=shadow[0], alpha=shadow[1], off=shadow[2])


def rich_img(lines, maxw=900, align="center", gap=10, shadow=(14, 0.75, (3, 6))):
    """several lines, each [text, font, size, color] (color may differ per line); no plate"""
    ims = [plain_text(t, col(c), s, maxw, f, align, shadow=(0, 0, (0, 0))) for t, f, s, c in lines]
    w = max(i.width for i in ims); h = sum(i.height for i in ims) + gap * (len(ims) - 1)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0)); y = 0
    for i in ims:
        x = 0 if align == "left" else (w - i.width) // 2
        img.alpha_composite(i, (x, y)); y += i.height + gap
    return shadowed(img, blur=shadow[0], alpha=shadow[1], off=shadow[2])


def photo_img(path, h=420, caption=None, border=8):
    """a picture with a thin white edge and a soft shadow (no card plate); optional caption under it"""
    ph = Image.open(path).convert("RGB"); r = h / ph.height
    ph = ph.resize((max(1, int(ph.width * r)), h), Image.LANCZOS)
    im = Image.new("RGBA", (ph.width + 2 * border, ph.height + 2 * border), WHITE + (255,)); im.paste(ph, (border, border))
    if caption:
        cap = plain_text(caption, WHITE, 40, max(im.width + 120, 300), "MR", shadow=(0, 0, (0, 0)))
        out = Image.new("RGBA", (max(im.width, cap.width), im.height + 10 + cap.height), (0, 0, 0, 0))
        out.alpha_composite(im, ((out.width - im.width) // 2, 0)); out.alpha_composite(cap, ((out.width - cap.width) // 2, im.height + 10))
        im = out
    return shadowed(im, blur=16, alpha=0.6, off=(4, 8))


def score_img(marks, size=54, gap=16):
    """a row of boxes like the chalkboard's: 'v' = tick (yellow), 'x' = cross (violet), '' = empty"""
    n = len(marks); s = size * SS; g = gap * SS; lw = 5 * SS
    img = Image.new("RGBA", (n * s + (n - 1) * g + 2 * lw, s + 2 * lw), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    for i, m in enumerate(marks):
        x0, y0 = lw + i * (s + g), lw
        d.rounded_rectangle((x0, y0, x0 + s, y0 + s), 8 * SS, outline=WHITE + (255,), width=lw)
        if m == "v":
            d.line((x0 + s * .2, y0 + s * .52, x0 + s * .42, y0 + s * .74, x0 + s * .82, y0 + s * .24), fill=CREAM + (255,), width=int(lw * 1.6), joint="curve")
        elif m == "x":
            d.line((x0 + s * .25, y0 + s * .25, x0 + s * .75, y0 + s * .75), fill=LAV + (255,), width=int(lw * 1.5))
            d.line((x0 + s * .75, y0 + s * .25, x0 + s * .25, y0 + s * .75), fill=LAV + (255,), width=int(lw * 1.5))
    return shadowed(img.resize((img.width // SS, img.height // SS), Image.LANCZOS), blur=10, alpha=0.7)


def stamp_img(text, col, size=64, angle=0, maxw=760, font="UB"):
    if PLAIN:
        return plain_text(text, col, size, maxw, font)
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    f, b, sp = fit_font(d0, text, MR if font == "MR" else UB, size * SS, (maxw - 60) * SS)
    padx, pady = 30 * SS, 20 * SS
    tw, th = b[2] - b[0], b[3] - b[1]
    img = Image.new("RGBA", (tw + 2 * padx, th + 2 * pady), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, img.width - 5, img.height - 5), 22 * SS, fill=PLUM + (215,), outline=col + (255,), width=6 * SS)
    d.multiline_text((padx - b[0], pady - b[1]), text, font=f, fill=col + (255,), align="center", spacing=sp)
    img = img.resize((img.width // SS, img.height // SS), Image.LANCZOS).rotate(angle, Image.BICUBIC, expand=True)
    return shadowed(img)


def sparkles_img(ph, seed):
    rr = np.random.default_rng(seed)
    w, h = 300, 340
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    for i in range(6):
        x, y = rr.uniform(.15, .85) * w * SS, rr.uniform(.12, .88) * h * SS
        k = max(0.0, math.sin(2 * math.pi * (ph * 1.6 + i / 6)))
        r = (14 + 30 * k) * SS * rr.uniform(.6, 1)
        d.polygon(star(x, y, r, r * .22, 4, rot=0), fill=(CREAM if i % 2 else WHITE) + (int(255 * (0.3 + .7 * k)),))
    return img.resize((w, h), Image.LANCZOS)


# ---------------------------------------------------------------- element model
class El:
    def __init__(self, t_in, t_out, cx, cy, make, anim="pop", dyn=False, bob=6.0, rot=0.0, d_in=0.28, cta_ok=False):
        self.t_in, self.t_out, self.cx, self.cy = t_in, t_out, cx, cy
        self.make, self.anim, self.dyn, self.bob, self.rot, self.d_in = make, anim, dyn, bob, rot, d_in
        self.cache = {}
        assert cta_ok or not any(a < t_out + 0.2 and t_in < b for a, b in CTA), f"overlay in CTA {t_in}"

    def img(self, tr):
        key = round(tr * 15) if self.dyn else 0
        if key not in self.cache:
            im = self.make(key / 15) if self.dyn else self.make
            arr = np.asarray(im).astype(np.float32) / 255.0
            self.cache[key] = arr
        return self.cache[key]


def ease_back(x):
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def ease_cubic(x):
    return 1 - (1 - x) ** 3


def place(frame_f, el, t):
    tail = 0.0 if el.anim == "subpop" else 0.2
    if t < el.t_in or t >= el.t_out + tail:
        return frame_f
    tr = t - el.t_in
    a_in = min(tr / el.d_in, 1.0); a_out = 0.0 if tail == 0 else max(0.0, (t - el.t_out) / 0.2)
    alpha = min(1.0, a_in * 2.5) * (1 - a_out)
    sc, rot, dx, dy = 1.0, el.rot, 0.0, 0.0
    if el.anim == "pop":
        sc = 0.4 + 0.6 * ease_back(a_in)
    elif el.anim == "stamp":
        sc = 2.2 - 1.2 * ease_cubic(a_in); alpha = min(1.0, a_in * 4) * (1 - a_out)
    elif el.anim == "slide_l":
        dx = -(1 - ease_cubic(a_in)) * 500
    elif el.anim == "slide_r":
        dx = (1 - ease_cubic(a_in)) * 500
    elif el.anim == "slide_u":
        dy = (1 - ease_cubic(a_in)) * 900
    elif el.anim == "rise":      # glides up 70 px while fading in
        dy = (1 - ease_cubic(a_in)) * 70
    elif el.anim == "drop":      # falls 70 px into place
        dy = -(1 - ease_cubic(a_in)) * 70
    elif el.anim == "grow":      # gentle zoom-in from 92 %
        sc = 0.92 + 0.08 * ease_cubic(a_in)
    elif el.anim == "subpop":
        sc = 0.85 + 0.15 * ease_back(a_in); alpha = min(1.0, a_in * 4) * (1 - a_out)
    sc *= 1 - 0.35 * a_out
    dy += math.sin(2 * math.pi * 0.7 * tr) * el.bob
    # (no rotation wobble: it read as "crooked" on screen)
    src = el.img(tr)
    h, w = src.shape[:2]
    R = cv2.getRotationMatrix2D((w / 2, h / 2), rot, sc)
    cxo, cyo = el.cx + dx, el.cy + dy
    half = int(math.hypot(w, h) * sc / 2) + 2
    x0, y0 = int(cxo - half), int(cyo - half)
    R[0, 2] += half - w / 2; R[1, 2] += half - h / 2
    warped = cv2.warpAffine(src, R, (2 * half, 2 * half), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
    xa, ya, xb, yb = max(x0, 0), max(y0, 0), min(x0 + 2 * half, W), min(y0 + 2 * half, H)
    if xa >= xb or ya >= yb:
        return frame_f
    s = warped[ya - y0:yb - y0, xa - x0:xb - x0]
    al = s[..., 3:4] * alpha
    if frame_f is None:
        frame_f = place.base.astype(np.float32)
    roi = frame_f[ya:yb, xa:xb]
    frame_f[ya:yb, xa:xb] = roi * (1 - al) + s[..., 2::-1] * 255.0 * al
    return frame_f


# ---------------------------------------------------------------- extra icons
def ic_calendar(p):
    def f(d, img, box):
        cx, cy, s = C(box); w2, h2 = s * .36, s * .34
        d.rounded_rectangle((cx - w2, cy - h2, cx + w2, cy + h2), int(s * .05), fill=WHITE)
        d.rounded_rectangle((cx - w2, cy - h2, cx + w2, cy - h2 + s * .17), int(s * .05), fill=LAV)
        d.rectangle((cx - w2, cy - h2 + s * .1, cx + w2, cy - h2 + s * .17), fill=LAV)
        for dx in (-.18, .18):
            d.rounded_rectangle((cx + s * dx - s * .02, cy - h2 - s * .06, cx + s * dx + s * .02, cy - h2 + s * .05), int(s * .01), fill=PLUM)
        for r in range(3):
            for c in range(4):
                x = cx - w2 + s * .12 + c * s * .16; y = cy - h2 + s * .28 + r * s * .13
                d.ellipse((x - s * .025, y - s * .025, x + s * .025, y + s * .025), fill=PLUM)
        if p > 0:  # red circle drawn around a date
            x = cx - w2 + s * .12 + 2 * s * .16; y = cy - h2 + s * .28 + s * .13; r = s * .075
            d.arc((x - r, y - r, x + r, y + r), -90, -90 + 360 * min(p, 1), fill=RED, width=int(s * .025))
    return f


def ic_check(n, rows=3):
    def f(d, img, box):
        cx, cy, s = C(box)
        for i in range(rows):
            y = cy - s * .26 + i * s * .26; x0 = cx - s * .36
            d.rounded_rectangle((x0, y - s * .08, x0 + s * .16, y + s * .08), int(s * .03), outline=WHITE, width=int(s * .02))
            d.rounded_rectangle((x0 + s * .24, y - s * .025, cx + s * .38, y + s * .025), int(s * .02), fill=LAV if i >= n else CREAM)
            if i < n:
                d.line((x0 + s * .03, y, x0 + s * .07, y + s * .05, x0 + s * .15, y - s * .07), fill=GREEN, width=int(s * .035), joint="curve")
    return f


def ic_bigcheck(d, img, box):
    cx, cy, s = C(box); r = s * .36
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=GREEN)
    d.line((cx - s * .17, cy, cx - s * .04, cy + s * .14, cx + s * .2, cy - s * .14), fill=PLUM, width=int(s * .07), joint="curve")


def ic_magnifier(ph):
    def f(d, img, box):
        cx, cy, s = C(box); cx += math.sin(ph * 6) * s * .05; r = s * .2
        d.line((cx + r * .7, cy + r * .7, cx + s * .33, cy + s * .33), fill=CREAM, width=int(s * .07))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0x40, 0x30, 0x70), outline=WHITE, width=int(s * .045))
        d.arc((cx - r * .6, cy - r * .6, cx + r * .6, cy + r * .6), 200, 260, fill=WHITE, width=int(s * .02))
    return f


def ic_warning(d, img, box):
    cx, cy, s = C(box); r = s * .38
    d.polygon([(cx, cy - r), (cx - r * 1.1, cy + r * .75), (cx + r * 1.1, cy + r * .75)], fill=CREAM)
    d.rounded_rectangle((cx - s * .03, cy - r * .45, cx + s * .03, cy + r * .2), int(s * .02), fill=PLUM)
    d.ellipse((cx - s * .035, cy + r * .35, cx + s * .035, cy + r * .35 + s * .07), fill=PLUM)


# ---------------------------------------------------------------- plan -> elements
COLORS = {"cream": CREAM, "white": WHITE, "lav": LAV, "plum": PLUM, "red": RED, "green": GREEN}
LX, RX, IY = 205, 875, 560   # card centres left/right of the head (1080x1920 output)
HX, HY = 50, 840             # tip header top-left
HX, HY = PLAN.get("header_pos", [HX, HY])
LX, RX, IY = PLAN.get("card_x", [LX, RX]) + [PLAN.get("card_y", IY)]
ELS, SFX_EV = [], []
col = lambda c: COLORS[c] if isinstance(c, str) else tuple(c)


def icon(spec):
    """Returns (make, dynamic). make is an Image (static) or f(seconds_since_in)->Image."""
    k = spec["icon"]; cap = spec.get("caption", ""); bd = col(spec.get("border", "lav"))
    c = lambda drawer: card(drawer, cap, border=bd)
    if k == "image":
        return card(ic_image(spec["file"]), cap, w=spec.get("w", 300), h=spec.get("h", 380), border=bd), False
    static = {"uni": ic_uni, "target": ic_target, "pause": ic_pause, "warning": ic_warning, "bigcheck": ic_bigcheck}
    if k in static:
        return c(static[k]), False
    if k == "medal":
        return c(ic_medal(spec.get("label", ""))), False
    if k == "bigtext":
        return c(ic_bigtext(spec["text"], col(spec.get("color", "cream")), spec.get("size", .34))), False
    if k == "counter":    # counts 0 -> to, starting `start` s after appearing, over `dur` s
        to, st, du = spec.get("to", 100), spec.get("start", 0.6), spec.get("dur", 0.45)
        return (lambda p: c(ic_bigtext(str(int(to * min(max((p - st) / du, 0), 1))), CREAM if p < st + du else GREEN, .3))), True
    if k == "calendar":
        return (lambda p: c(ic_calendar(max(0, (p - 0.3) / 0.6)))), True
    if k == "checklist":  # rows tick one by one every `step` s
        rows, step = spec.get("rows", 3), spec.get("step", 0.25)
        return (lambda p: c(ic_check(min(rows, int(p / step) + 1), rows))), True
    if k == "magnifier":
        return (lambda p: c(ic_magnifier(p))), True
    if k == "book_speed":
        return (lambda p: c(ic_book_speed(p))), True
    if k == "books":      # a book drops on the stack at each offset in `drops` (seconds after appearing)
        drops = spec.get("drops", [0, .35, .8, 1.3, 1.6, 2.0])
        return (lambda p: c(ic_books(sum(1 for d in drops if p >= d)))), True
    if k == "clock":
        sp = spec.get("speed", 900)
        return (lambda p: c(ic_clock(p * sp))), True
    if k == "battery_drain":
        return (lambda p: c(ic_battery(max(0.04, 1 - p / spec.get("dur", 2.4)), False))), True
    if k == "battery_charge":
        return (lambda p: c(ic_battery(min(1, 0.1 + p / spec.get("dur", 1.1)), True))), True
    if k == "quote":
        return (lambda p: c(ic_quote((p * 2) % 1.0))), True
    if k == "lifebuoy":
        return (lambda p: c(ic_buoy(p * 220))), True
    if k == "medals_strike":
        at = spec.get("strike_at", 0.8)
        return (lambda p: c(ic_medals_strike(min(max((p - at) / 0.4, 0), 1)))), True
    raise ValueError(f"unknown icon {k}")


def add_sfx(t, name, gain):
    if name and (PLAN.get("sfx_allow") is None or name in PLAN["sfx_allow"]):
        SFX_EV.append((t, name, gain))


def header_img(n, l1, l2):
    """big lavender number + plum plate with two lines; everything aligned on real glyph boxes"""
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    fn = UB(170 * SS); bn = d0.textbbox((0, 0), str(n), font=fn)
    f1, b1, _ = fit_font(d0, l1, UB, 44 * SS, 520 * SS); f2, b2, _ = fit_font(d0, l2, UB, 44 * SS, 520 * SS)
    lh = max(b1[3] - b1[1], b2[3] - b2[1]); gap = 14 * SS; padx, pady = 26 * SS, 22 * SS
    pw = max(b1[2] - b1[0], b2[2] - b2[0]) + 2 * padx; ph = 2 * lh + gap + 2 * pady
    nw, nh = bn[2] - bn[0], bn[3] - bn[1]
    W_, H_ = nw + 18 * SS + pw, max(nh, ph)
    img = Image.new("RGBA", (W_, H_), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.text((-bn[0], (H_ - nh) / 2 - bn[1]), str(n), font=fn, fill=LAV + (255,))
    px, py = nw + 18 * SS, (H_ - ph) / 2
    if not PLAIN:
        d.rounded_rectangle((px, py, px + pw, py + ph), 26 * SS, fill=PLUM + (215,))
    else:
        padx = 4 * SS
    d.text((px + padx - b1[0], py + pady - b1[1]), l1, font=f1, fill=WHITE + (255,))
    d.text((px + padx - b2[0], py + pady + lh + gap - b2[1]), l2, font=f2, fill=CREAM + (255,))
    return shadowed(img.resize((W_ // SS, H_ // SS), Image.LANCZOS), **({"blur": 14, "alpha": 0.75, "off": (3, 6)} if PLAIN else {}))


for h in PLAN.get("headers", []):
    im = header_img(h["n"], h["l1"], h["l2"])
    hx, hy = h.get("pos", (HX, HY))
    ELS.append(El(h["t"], h["out"], hx + im.width / 2, hy + im.height / 2, im, anim=h.get("anim", "slide_l"), bob=0, d_in=0.3))
    ELS[-1].behind = h.get("behind", False)
    add_sfx(max(h["t"] - 0.1, 0), h.get("sfx_in", "swoosh_fast"), -9)
    add_sfx(h["t"] + 0.02, h.get("sfx_hit", "zoom_impact"), -8)

for cd in PLAN.get("cards", []):
    make, dyn = icon(cd)
    x = cd["x"] if "x" in cd else {"L": LX, "R": RX}.get(cd.get("side", "R"), RX)
    ELS.append(El(cd["t"], cd["out"], x, cd.get("y", IY), make, anim=cd.get("anim", "pop"), dyn=dyn))
    add_sfx(cd["t"], cd.get("sfx", "pop_light"), cd.get("gain", -8))

for st in PLAN.get("stamps", []):
    ELS.append(El(st["t"], st["out"], st.get("x", 540), st.get("y", 1060),
                  stamp_img(st["text"], col(st.get("color", "cream")), st.get("size", 72), st.get("angle", 0), st.get("maxw", 760), st.get("font", "UB")),
                  anim=st.get("anim", "stamp"), bob=0, d_in=st.get("d_in", 0.16)))
    ELS[-1].behind = st.get("behind", False)
    add_sfx(st["t"] + 0.08, st.get("sfx", "pop_hard"), st.get("gain", -8))

for rt in PLAN.get("rich", []):     # multi-line plain text: lines = [[text, "UB"|"MR", size, color], ...]
    ELS.append(El(rt["t"], rt["out"], rt.get("x", 540), rt.get("y", 1000), rich_img(rt["lines"], rt.get("maxw", 900), rt.get("align", "center")),
                  anim=rt.get("anim", "rise"), bob=0, d_in=rt.get("d_in", 0.3)))
    ELS[-1].behind = rt.get("behind", False)
    add_sfx(rt["t"], rt.get("sfx"), rt.get("gain", -24))

for ph in PLAN.get("photos", []):   # pictures (portraits, covers) without a card plate
    ELS.append(El(ph["t"], ph["out"], ph["x"], ph["y"], photo_img(ph["file"], ph.get("h", 420), ph.get("caption")),
                  anim=ph.get("anim", "pop"), bob=ph.get("bob", 3), d_in=ph.get("d_in", 0.28)))
    ELS[-1].behind = ph.get("behind", False)
    add_sfx(ph["t"], ph.get("sfx"), ph.get("gain", -24))

for sc in PLAN.get("scores", []):   # tally boxes, e.g. ["x", "x", "v", ""]
    ELS.append(El(sc["t"], sc["out"], sc.get("x", 540), sc.get("y", 330), score_img(sc["marks"], sc.get("size", 54)),
                  anim=sc.get("anim", "none"), bob=0, d_in=sc.get("d_in", 0.2)))
    add_sfx(sc["t"], sc.get("sfx"), sc.get("gain", -24))

def _fit_lines(tx):
    fw = tx.get("fit_w"); out = []
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    for l in tx["lines"]:
        mk = UB if l[1] == "UB" else MR; size = l[2]
        while fw and size > 14 and d0.textbbox((0, 0), l[0], font=mk(size))[2] > fw:
            size -= 2
        out.append((l[0], mk(size), col(l[3])))
    return out


for tx in PLAN.get("texts", []):
    lines = _fit_lines(tx)
    ELS.append(El(tx["t"], tx["out"], tx.get("x", 540), tx.get("y", 1000), text_img(lines, tx.get("align", "center")),
                  anim=tx.get("anim", "pop"), bob=tx.get("bob", 3), d_in=tx.get("d_in", 0.18)))
    ELS[-1].behind = tx.get("behind", False)
    add_sfx(tx["t"], tx.get("sfx"), tx.get("gain", -9))

for sp in PLAN.get("sparkles", []):
    ELS.append(El(sp["t"], sp["out"], LX if sp.get("side", "L") == "L" else RX, sp.get("y", 520),
                  (lambda seed: (lambda p: sparkles_img(p, seed)))(len(ELS)), dyn=True, bob=0, anim="fade"))
    add_sfx(sp["t"], sp.get("sfx"), sp.get("gain", -10))

RB = lambda s: ImageFont.truetype(FONTS + "Rubik-SemiBold.ttf", s)

# --- brand plate (persistent semi-transparent "тгк: ..." near the top, below TikTok's UI band)
if PLAN.get("brand"):
    b = PLAN["brand"]; f = MR(b.get("size", 40))
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1))); bb = d0.textbbox((0, 0), b["text"], font=f)
    padx, pady = 30, 14
    im = Image.new("RGBA", (bb[2] - bb[0] + 2 * padx, bb[3] - bb[1] + 2 * pady), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), im.height // 2, fill=(LAV + (120,)) if PLAIN else (PLUM + (150,)))
    d.text((padx - bb[0], pady - bb[1]), b["text"], font=f, fill=(255, 255, 255, 235))
    a = b.get("alpha", 0.6); im.putalpha(im.split()[3].point(lambda v: int(v * a)))
    ELS.append(El(0, 1e9, 540, b.get("y", 250), im, anim="none", bob=0, d_in=0.001, cta_ok=True))
    ELS[-1].no_safe = True  # the brand plate is meant to sit at the top


# --- word-by-word subtitles (Rubik SemiBold, white; highlighted words in cream)
def _clean(w):
    w = w.strip(" \"“”.,!:;…")  # keep «» around titles and ? at questions
    return w if w not in ("«", "»", "?") else ""


if PLAN.get("subtitles"):
    sb = PLAN["subtitles"]; words = sb["words"]; hl = {h.lower() for h in sb.get("highlight", [])}
    size, sy = sb.get("size", 66), sb.get("y", 1330)
    cache = {}
    for i, (ws, we, w) in enumerate(words):
        w = _clean(w)
        if not w:
            continue
        nxt = words[i + 1][0] if i + 1 < len(words) else we + 0.4
        end = min(nxt, we + sb.get("hold", 0.35))
        x, y, zs = 540, sy, size
        for z in sb.get("zones", []):  # [t0, t1, x, y(, size)]: move subtitles while e.g. a phone screen is shown
            if z[0] <= ws < z[1]:
                x, y = z[2], z[3]; zs = z[4] if len(z) > 4 else size
        key = (w, w.lower() in hl, zs)
        if key not in cache:
            cache[key] = text_img([(w, RB(zs), CREAM if key[1] else WHITE)], align="center")
        ELS.append(El(ws, end, x, y, cache[key], anim="subpop", bob=0, d_in=0.12, cta_ok=True))


# --- phone/screen inserts from screenshots: slide up, optional typing reveal, taps, scrolling
def _screen_maker(sp):
    w = sp.get("w", 470)
    src_im = Image.open(sp["img"]).convert("RGB")
    src_im = src_im.resize((w, int(src_im.height * w / src_im.width)), Image.LANCZOS)
    ih = src_im.height; h = min(sp.get("h", 840), ih)
    smooth = lambda q: q * q * (3 - 2 * q)

    def make(p):
        off = 0
        if sp.get("scroll") and ih > h:
            st, du = sp["scroll"]; off = int(smooth(min(max((p - st) / du, 0), 1)) * (ih - h))
        im = src_im.crop((0, off, w, off + h)).convert("RGBA"); d = ImageDraw.Draw(im)
        ty = sp.get("type")
        if ty:  # hide the not-yet-typed part of a text field
            fx0, fy0, fx1, fy1 = ty["box"]; x0, y0, x1, y1 = fx0 * w, fy0 * ih - off, fx1 * w, fy1 * ih - off
            r = min(max((p - ty.get("start", 0.2)) / ty.get("dur", 0.8), 0), 1); xr = x0 + r * (x1 - x0)
            bg = src_im.getpixel((min(int(x1) - 2, w - 1), int((fy0 + fy1) / 2 * ih)))
            if r < 1:
                d.rectangle((xr, y0, x1, y1), fill=bg + (255,))
            if r < 1 or int(p * 3) % 2 == 0:
                d.rectangle((xr + 2, y0 + (y1 - y0) * .2, xr + 5, y1 - (y1 - y0) * .2), fill=(255, 255, 255, 255))
        for dt, fx, fy in sp.get("taps", []):
            k = (p - dt) / 0.6
            if 0 <= k < 1:
                cx, cy = fx * w, fy * ih - off; rr = 18 + 50 * k
                d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(255, 255, 255, int(255 * (1 - k))), width=6)
                d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=(255, 255, 255, int(160 * (1 - k))))
        mask = Image.new("L", im.size, 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), 34, fill=255)
        im.putalpha(Image.fromarray(np.minimum(np.asarray(im.split()[3]), np.asarray(mask))))
        frame = Image.new("RGBA", (w + 12, h + 12), (0, 0, 0, 0))
        ImageDraw.Draw(frame).rounded_rectangle((0, 0, w + 11, h + 11), 40, fill=LAV + (255,))
        frame.paste(im, (6, 6), im)
        return shadowed(frame, blur=16, alpha=0.6)
    return make


for sp in PLAN.get("screens", []):
    ELS.append(El(sp["t"], sp["out"], sp.get("x", 300), sp.get("y", 1150), _screen_maker(sp), anim=sp.get("anim", "slide_u"),
                  dyn=True, bob=sp.get("bob", 0), d_in=sp.get("d_in", 0.35), cta_ok=True))
    add_sfx(sp["t"], sp.get("sfx", "whoosh"), sp.get("gain", -12))
    for dt, *_ in sp.get("taps", []):
        add_sfx(sp["t"] + dt, sp.get("tap_sfx", "pop_bubble"), sp.get("tap_gain", -12))
    if sp.get("type"):
        ty = sp["type"]; n = ty.get("ticks", 8)
        for i in range(n):
            add_sfx(sp["t"] + ty.get("start", 0.2) + i * ty.get("dur", 0.8) / n, "typing", -20)

for e in PLAN.get("sfx", []):
    add_sfx(e[0], e[1], e[2])

ELS.sort(key=lambda e: e.anim == "subpop")  # subtitles are always the top layer


def safe_report():
    """TikTok safe zones on the 1080x1920 output + speaker faces. Flags overlays that break them."""
    Z = PLAN.get("safe", {"top": 250, "bottom": 1560, "left": 40, "right": 1040, "btn_x": 900, "btn_y": 760})
    faces = json.load(open(PLAN["faces"])) if PLAN.get("faces") else []
    FR = [tuple(f) for f in PLAN.get("framing", [])]
    bad = []
    for el in ELS:
        if el.anim == "subpop" or getattr(el, "no_safe", False):
            continue
        for t in (el.t_in + 0.4, (el.t_in + min(el.t_out, el.t_in + 60)) / 2):
            if t >= el.t_out + 0.1:
                continue
            im = el.make(0.5) if el.dyn else el.make
            w, h = im.size
            bb = Image.fromarray(((np.asarray(im)[..., 3] > 70) * 255).astype(np.uint8)).getbbox() or (0, 0, w, h)   # visible part, no soft shadow
            x0, y0, x1, y1 = el.cx - w / 2 + bb[0], el.cy - h / 2 + bb[1], el.cx - w / 2 + bb[2], el.cy - h / 2 + bb[3]
            why = []
            if y0 < Z["top"]: why.append(f"top band (y0={y0:.0f})")
            if y1 > Z["bottom"]: why.append(f"bottom band (y1={y1:.0f})")
            if x0 < Z["left"] or x1 > Z["right"]: why.append("side margin")
            if x1 > Z["btn_x"] and y1 > Z["btn_y"]: why.append("TikTok buttons (right-bottom)")
            f = next((f for f in FR if f[0] <= t < f[1]), None)
            s_ = (f[2] + f[3]) / 2 if f else 1.0; ax, ay = (f[5] if f and len(f) > 5 else PLAN.get("anchor", [540, 720]))
            fs = next((fb for tt, fb in reversed(faces) if tt <= t), []) if faces else []
            for fx, fy, fw, fh, sc in fs:
                if sc < 0.75 or fy > 1000: continue
                cx_, cy_ = ax + s_ * (fx - ax), ay + s_ * (fy - ay)
                if cx_ < -10 or cx_ > 1090:      # face is outside the frame at this zoom: nothing to protect
                    continue
                hw, up, dn = 0.70 * fw * s_, 0.90 * fw * s_, 0.65 * fw * s_    # head incl. hair, from the detector box
                if x0 < cx_ + hw and x1 > cx_ - hw and y0 < cy_ + dn and y1 > cy_ - up:
                    why.append(f"covers a face at t={t:.1f}")
            if why: bad.append((round(el.t_in, 2), round(el.cx), round(el.cy), "; ".join(sorted(set(why)))))
    for b in sorted(set(bad)): print("SAFE-ZONE WARNING t=%s centre=(%s,%s): %s" % b)
    print(f"safe-zone check: {len(set(bad))} warning(s)")


safe_report()
FRAMING = [tuple(f) for f in PLAN.get("framing", [])]
SHAKES = PLAN.get("shakes", [])
FLASHES = PLAN.get("flashes", [])
add_sfx_shake = PLAN.get("shake_sfx", "zoom_impact")
for t in SHAKES:
    if not any(abs(t - e[0]) < 0.15 for e in SFX_EV):
        add_sfx(t, add_sfx_shake, -11)
if PLAN.get("whoosh_on_punch", True):  # quiet sweep on punch-ins that have no other sound nearby
    for f in FRAMING:
        if f[4] and not in_cta(f[0]) and not any(abs(f[0] - e[0]) < 0.4 for e in SFX_EV):
            add_sfx(f[0], "sweep", -18)


# ---------------------------------------------------------------- framing (zoom/shake/flash)
def scale_at(t):
    if in_cta(t):
        return 1.0
    for f in FRAMING:
        t0, t1, s0, s1, punch = f[:5]
        if t0 <= t < t1:
            p = (t - t0) / (t1 - t0); s = s0 + (s1 - s0) * p
            if punch:
                k = ease_cubic(min((t - t0) / 0.16, 1.0)); s = 1 + (s - 1) * k
            return s
    return 1.0


def anchor_at(t):
    for f in FRAMING:
        if f[0] <= t < f[1] and len(f) > 5:
            return tuple(f[5])
    return ANCHOR


SHAKE_OFF = np.random.default_rng(3).uniform(-1, 1, (4000, 2))


def shake_at(t, n):
    for s in SHAKES:
        if s <= t < s + 0.35:
            return SHAKE_OFF[n] * (1 - (t - s) / 0.35) ** 2 * 22
    return (0.0, 0.0)


def flash_at(t):
    for f in FLASHES:
        if f - 0.03 <= t < f + 0.2:
            return 0.5 * (1 - max(0, t - f) / 0.2)
    return 0.0


BEHIND = [el for el in ELS if getattr(el, "behind", False)]
FRONT = [el for el in ELS if not getattr(el, "behind", False)]
_SEG, _MPREV = None, [None, -9]


def person_mask(src_frame, t, n):
    """soft person mask on the OUTPUT frame: MediaPipe multiclass selfie segmenter on the source frame
    (rows above PLAN["mask_top"] ignored: portraits on the wall), smoothed over time, warped like the picture."""
    global _SEG
    if _SEG is None:
        import mediapipe as mp
        from mediapipe.tasks.python import vision, BaseOptions
        _SEG = (mp, vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=BaseOptions(model_asset_path=PLAN["seg_model"]), output_confidence_masks=True)))
    mp, seg = _SEG
    r = seg.segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(src_frame[..., ::-1])))
    cm = r.confidence_masks
    m = 1.0 - cm[0].numpy_view() if len(cm) > 1 else cm[0].numpy_view()   # multiclass: class 0 = background
    m = cv2.resize(np.ascontiguousarray(m, dtype=np.float32), (SW, SH))
    m[:int(PLAN.get("mask_top", 0) * SH / H)] = 0
    m = np.clip((m - 0.35) / 0.3, 0, 1)
    if _MPREV[0] is not None and n - _MPREV[1] == 1:
        m = 0.6 * m + 0.4 * _MPREV[0]
    _MPREV[0], _MPREV[1] = m, n
    m = cv2.GaussianBlur(m, (0, 0), 2.0)
    s = scale_at(t)
    if abs(s - 1) > 1e-4 or SW != W:
        k = s * W / SW; ax, ay = anchor_at(t); dx, dy = (0.0, 0.0) if in_cta(t) else shake_at(t, n % 4000)
        M = np.array([[k, 0, ax * (1 - s) + dx], [0, k, ay * (1 - s) + dy]], np.float32)
        m = cv2.warpAffine(m, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return m[..., None]


probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "stream=width,height,r_frame_rate:stream_side_data=rotation", "-of", "json", SRC],
                                  capture_output=True, check=True).stdout)["streams"][0]
SW, SH = probe["width"], probe["height"]
if abs(SW / SH - W / H) > 0.01:
    sys.exit(f"source must be 9:16 (got {SW}x{SH})")
num_, den_ = map(int, probe["r_frame_rate"].split("/")); FPS = num_ / den_


def transform(frame, t, n):
    s = scale_at(t); dx, dy = (0.0, 0.0) if in_cta(t) else shake_at(t, n)
    if dx or dy:
        s = max(s, 1.03)
    if abs(s - 1) < 1e-4 and not (dx or dy):
        return frame if SW == W else cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA)
    k = s * W / SW; ax, ay = anchor_at(t)
    M = np.array([[k, 0, ax * (1 - s) + dx], [0, k, ay * (1 - s) + dy]], np.float32)
    return cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_AREA if SW > W else cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REFLECT)


# ---------------------------------------------------------------- audio
def load_mp3(path):
    if not os.path.exists(path):
        path = path[:-4] + ".wav"
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return x / (np.max(np.abs(x)) + 1e-9)


def build_audio(path_out):
    tmp = path_out + ".voice.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", SRC, "-vn", "-af",
                    "highpass=f=80,afftdn=nf=-30:nr=8,acompressor=threshold=-18dB:ratio=2.5:attack=10:release=150,"
                    "loudnorm=I=-14.5:LRA=9:TP=-2", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", tmp], check=True)
    with wave.open(tmp) as wf:
        v = np.frombuffer(wf.readframes(wf.getnframes()), np.int16).astype(np.float32).reshape(-1, 2) / 32768
    lib, mix = {}, v.copy()
    for t, name, g in SFX_EV:
        assert PLAN.get("cta_sfx_ok") or not in_cta(t), f"sound effect inside CTA at {t}s"
        if name not in lib:
            lib[name] = load_mp3(os.path.join(SFXDIR, name + ".mp3"))
        g = g + PLAN.get("sfx_gain", 0) + PLAN.get("sfx_trim", {}).get(name, 0)
        x = lib[name] * (10 ** (g / 20)); st = int(max(t, 0) * 48000); en = min(st + len(x), len(mix))
        for a, b in CTA:  # never let an effect ring on into the CTA
            if st < int(a * 48000) < en:
                en = int(a * 48000)
        if en <= st:
            continue
        fade = np.ones(en - st, np.float32); fl = min(2400, len(fade)); fade[-fl:] = np.linspace(1, 0, fl)
        mix[st:en] += (x[:en - st] * fade)[:, None]
    with wave.open(path_out, "w") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(48000)
        wf.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())
    os.remove(tmp)


AUD = OUT + ".mix.wav"
build_audio(AUD)

# ---------------------------------------------------------------- video
dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", SRC, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                        "-r", probe["r_frame_rate"], "-i", "-", "-i", AUD, "-map", "0:v", "-map", "1:a",
                        "-af", "alimiter=limit=0.84:level=false", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", OUT],
                       stdin=subprocess.PIPE)
n, fs = 0, SW * SH * 3
while True:
    buf = dec.stdout.read(fs)
    if len(buf) < fs:
        break
    t = n / FPS
    fr = transform(np.frombuffer(buf, np.uint8).reshape(SH, SW, 3), t, n % 4000)
    place.base = fr
    ff = None
    act_b = [el for el in BEHIND if el.t_in <= t < el.t_out + 0.2]
    if act_b:
        for el in act_b:
            ff = place(ff, el, t)
        if ff is not None:
            m = person_mask(np.frombuffer(buf, np.uint8).reshape(SH, SW, 3), t, n)
            ff = ff * (1 - m) + fr.astype(np.float32) * m
    for el in FRONT:
        ff = place(ff, el, t)
    fl = flash_at(t)
    if fl > 0:
        ff = (fr.astype(np.float32) if ff is None else ff) * (1 - fl) + 255 * fl
    out = fr if ff is None else np.clip(ff, 0, 255).astype(np.uint8)
    enc.stdin.write(np.ascontiguousarray(out).tobytes())
    n += 1
enc.stdin.close(); enc.wait(); dec.wait(); os.remove(AUD)
print(f"done: {n} frames -> {OUT}")
