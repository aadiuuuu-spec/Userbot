"""Generate polished, lightweight Telegram GIFs on demand for visual commands."""
from __future__ import annotations

import math
import os
import random

from PIL import Image, ImageDraw, ImageFont, ImageFilter

SIZE = 360
ALLOWED = {
    "love", "heart", "rocket", "scan", "matrix", "surprise",
    "loading", "glitch", "pacman", "cat", "duck", "bunny",
}


def _font(size: int, bold: bool = False):
    paths = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    try:
        return ImageFont.truetype(paths[0], size)
    except OSError:
        return ImageFont.load_default()


def _background(accent: tuple[int, int, int], stars: list[tuple[int, int]]) -> Image.Image:
    base = Image.new("RGB", (SIZE, SIZE), (7, 10, 22))
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((54, 45, 306, 305), fill=(*accent, 105))
    glow = glow.filter(ImageFilter.GaussianBlur(78))
    base = Image.alpha_composite(base.convert("RGBA"), glow)
    d = ImageDraw.Draw(base)
    for x, y in stars:
        d.ellipse((x, y, x + 2, y + 2), fill=(105, 122, 155, 170))
    return base


def _label(draw, text: str, y: int, size: int = 17, color=(225, 233, 248, 255)):
    draw.text((SIZE // 2, y), text, font=_font(size, True), fill=color, anchor="mm")


def ensure_visual_asset(name: str) -> str:
    """Create one cached GIF asset and return its absolute path."""
    if name not in ALLOWED:
        raise ValueError("Unknown visual asset")
    root = os.path.join(os.path.dirname(__file__), "assets", "animations")
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, f"{name}.gif")
    if os.path.isfile(path) and os.path.getsize(path) > 1000:
        return path

    rng = random.Random(2407 + sum(ord(ch) for ch in name))
    stars = [(rng.randrange(SIZE), rng.randrange(SIZE)) for _ in range(34)]
    accents = {
        "love": (145, 35, 85), "heart": (25, 115, 112),
        "rocket": (45, 70, 150), "scan": (20, 125, 100),
        "matrix": (15, 105, 55), "surprise": (105, 55, 125),
        "loading": (45, 100, 155), "glitch": (105, 35, 105),
        "pacman": (125, 90, 30), "cat": (100, 65, 135),
        "duck": (125, 90, 25), "bunny": (115, 65, 95),
    }
    frames = []
    count = 20

    for i in range(count):
        im = _background(accents[name], stars)
        d = ImageDraw.Draw(im)
        if name == "love":
            _label(d, "A LITTLE LOVE", 57, 19)
            scale = 1 + .06 * math.sin(i * math.tau / count * 2)
            pts = []
            for k in range(150):
                a = math.tau * k / 150
                x = 16 * math.sin(a) ** 3
                y = 13 * math.cos(a) - 5 * math.cos(2*a) - 2 * math.cos(3*a) - math.cos(4*a)
                pts.append((180 + x * 6.2 * scale, 180 + 12 - y * 6.2 * scale))
            layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
            ImageDraw.Draw(layer).polygon(pts, fill=(255, 58, 125, 225))
            layer = layer.filter(ImageFilter.GaussianBlur(11))
            im = Image.alpha_composite(im, layer)
            d = ImageDraw.Draw(im)
            d.line(pts + [pts[0]], fill=(255, 155, 194, 255), width=2)
            _label(d, "made with care", 310, 13, (195, 178, 208, 255))

        elif name == "heart":
            _label(d, "HEARTBEAT", 62, 20)
            pts = []
            phase_shift = i / count * 2.4
            for x in range(34, 327, 2):
                phase = ((x - 34) / 293 * 2.4 - phase_shift) % 1
                pulse = math.exp(-((phase - .52) / .075) ** 2)
                y = 183 - 72 * pulse * math.sin((phase - .36) * math.pi * 5) if .34 < phase < .7 else 183
                pts.append((x, y))
            d.line(pts, fill=(80, 248, 205, 255), width=3)
            _label(d, "steady  ·  strong", 306, 13, (168, 211, 211, 255))

        elif name == "rocket":
            _label(d, "MISSION CONTROL", 54, 17)
            x, y = 180 + int(5 * math.sin(i * .5)), 240 - i * 7
            d.ellipse((x-15, y+12, x+15, y+58), fill=(72, 105, 175, 255))
            d.polygon([(x-8, y+18), (x, y+68+rng.randrange(0, 7)), (x+8, y+18)], fill=(255, 151, 65, 255))
            d.polygon([(x-6, y+20), (x, y+49), (x+6, y+20)], fill=(255, 225, 150, 255))
            d.ellipse((x-12, y-44, x+12, y+28), fill=(226, 236, 248, 255), outline=(120, 165, 210, 255), width=2)
            d.polygon([(x-11, y+6), (x-28, y+31), (x-9, y+25)], fill=(226, 82, 105, 255))
            d.polygon([(x+11, y+6), (x+28, y+31), (x+9, y+25)], fill=(226, 82, 105, 255))
            d.ellipse((x-6, y-19, x+6, y-7), fill=(65, 180, 220, 255))
            _label(d, "LIFTOFF", 320, 20)

        elif name == "scan":
            _label(d, "SYSTEM SCAN", 57, 19)
            for x in range(43, 330, 30):
                d.line((x, 92, x, 275), fill=(28, 82, 82, 255), width=1)
            for y in range(95, 276, 30):
                d.line((38, y, 322, y), fill=(28, 82, 82, 255), width=1)
            sx = 42 + int(i / (count - 1) * 275)
            d.rectangle((sx-3, 93, sx+3, 275), fill=(80, 250, 190, 100))
            d.line((sx, 93, sx, 275), fill=(90, 255, 200, 255), width=2)
            d.rounded_rectangle((80, 132, 280, 240), radius=12, outline=(65, 195, 160, 255), width=2)
            d.ellipse((163, 160, 197, 194), outline=(110, 255, 210, 255), width=2)
            d.line((180, 177, 180, 218), fill=(110, 255, 210, 255), width=2)
            _label(d, "VISUAL SIMULATION", 310, 12, (157, 218, 204, 255))

        elif name == "matrix":
            _label(d, "DATA STREAM", 54, 18)
            for col, x in enumerate(range(42, 330, 14)):
                head = (col * 3 + i * 2) % 16
                for j in range(12):
                    if (j - head) % 16 < 8:
                        ch = rng.choice("01ABCDEF")
                        color = (120, 255, 160, 255) if j == head else (38, 150, 90, 255)
                        d.text((x, 91 + j * 16), ch, font=_font(12, True), fill=color)
            _label(d, "CONNECTION ESTABLISHED", 319, 12, (171, 235, 192, 255))

        elif name == "surprise":
            _label(d, "A LITTLE SURPRISE", 58, 18)
            palette = [(255, 110, 135), (255, 205, 90), (100, 210, 255), (150, 235, 180), (210, 150, 255)]
            for _ in range(58):
                angle = rng.random() * math.tau
                speed = rng.uniform(2, 6)
                radius = rng.randrange(2, 5)
                x = 180 + math.cos(angle) * speed * i * 1.3
                y = 180 + math.sin(angle) * speed * i * 1.3 + .06 * i * i
                if 0 <= x < SIZE and 0 <= y < SIZE:
                    c = rng.choice(palette)
                    d.rounded_rectangle((x-radius, y-radius, x+radius, y+radius), radius=2, fill=(*c, 255))
            _label(d, "CONFETTI", 312, 14)

        elif name == "loading":
            _label(d, "PLEASE WAIT", 75, 18)
            d.arc((104, 105, 256, 257), -90, 270, fill=(40, 75, 105, 255), width=11)
            d.arc((104, 105, 256, 257), -90, -90 + 360 * (i + 1) / count, fill=(100, 210, 255, 255), width=11)
            d.text((180, 181), f"{int((i + 1) / count * 100)}%", font=_font(31, True), fill=(235, 247, 255, 255), anchor="mm")
            _label(d, "PROCESSING", 300, 13, (155, 190, 215, 255))

        elif name == "glitch":
            _label(d, "SIGNAL DISTORTION", 65, 17)
            shift = rng.randrange(-8, 9)
            d.text((180 + shift, 180), "SIGNAL LOST", font=_font(26, True), fill=(255, 75, 120, 255), anchor="mm")
            d.text((180 - shift, 180), "SIGNAL LOST", font=_font(26, True), fill=(75, 220, 255, 255), anchor="mm")
            d.text((180, 180), "SIGNAL LOST", font=_font(26, True), fill=(240, 244, 255, 255), anchor="mm")
            for _ in range(5):
                y = rng.randrange(115, 260)
                x = rng.randrange(15, 270)
                d.rectangle((x, y, x + rng.randrange(35, 90), y + 3), fill=rng.choice([(255, 70, 110, 255), (70, 220, 255, 255), (185, 100, 255, 255)]))
            _label(d, "RECONNECTING", 306, 13, (185, 190, 215, 255))

        elif name == "pacman":
            _label(d, "ARCADE MODE", 66, 18)
            mouth = .08 + .28 * (.5 + .5 * math.sin(i / count * math.tau * 2))
            start = mouth * 180
            x = 60 + int(i / (count - 1) * 240)
            d.pieslice((x-33, 150, x+33, 216), start=start, end=360-start, fill=(255, 211, 65, 255), outline=(255, 235, 150, 255), width=2)
            for j in range(6):
                px = 85 + j * 34
                d.ellipse((px, 179, px+5, 184), fill=(255, 230, 160, 255))
            _label(d, "NOM NOM NOM", 310, 14, (215, 196, 145, 255))

        else:
            _label(d, {"cat": "LITTLE CAT", "duck": "LITTLE DUCK", "bunny": "LITTLE BUNNY"}[name], 62, 18)
            x, y = 180, 185 + int(4 * math.sin(i * math.tau / count * 2))
            if name == "cat":
                d.ellipse((x-55, y-52, x+55, y+55), fill=(180, 165, 190, 255), outline=(230, 218, 240, 255), width=2)
                d.polygon([(x-45,y-15),(x-42,y-75),(x-7,y-44)], fill=(180,165,190,255))
                d.polygon([(x+45,y-15),(x+42,y-75),(x+7,y-44)], fill=(180,165,190,255))
                d.ellipse((x-28,y-4,x-17,y+8), fill=(40,35,60,255))
                d.ellipse((x+17,y-4,x+28,y+8), fill=(40,35,60,255))
                d.ellipse((x-4,y+15,x+4,y+22), fill=(225,130,165,255))
                _label(d, "PURRFECTLY CALM", 310, 13, (195,186,210,255))
            elif name == "duck":
                d.ellipse((x-54,y-12,x+54,y+65), fill=(255,220,95,255), outline=(255,240,170,255), width=2)
                d.ellipse((x-34,y-62,x+36,y+12), fill=(255,225,105,255), outline=(255,240,170,255), width=2)
                d.polygon([(x+24,y-10),(x+74,y+2),(x+24,y+10)], fill=(255,145,65,255))
                d.ellipse((x+8,y-42,x+18,y-31), fill=(40,45,55,255))
                _label(d, "JUST WADDLING BY", 310, 13, (215,196,145,255))
            else:
                d.ellipse((x-48,y-18,x+48,y+70), fill=(235,225,225,255), outline=(255,250,250,255), width=2)
                d.ellipse((x-38,y-110,x-5,y-5), fill=(235,225,225,255))
                d.ellipse((x+5,y-110,x+38,y-5), fill=(235,225,225,255))
                d.ellipse((x-23,y+4,x-13,y+15), fill=(50,45,55,255))
                d.ellipse((x+13,y+4,x+23,y+15), fill=(50,45,55,255))
                d.ellipse((x-4,y+25,x+4,y+32), fill=(230,145,165,255))
                _label(d, "A SOFT HELLO", 310, 13, (215,196,210,255))

        frames.append(im.convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE))

    frames[0].save(
        path, save_all=True, append_images=frames[1:], duration=75,
        loop=0, optimize=True, disposal=2,
    )
    return path
