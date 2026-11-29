"""
Generates the PWA icon set into static/icons/ (re-run if you change the artwork).

    python scripts/generate_icons.py
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "static", "icons")
BG = (15, 23, 42, 255)        # slate-900
ACCENT = (16, 185, 129, 255)  # emerald-500


def bolt_points(size, scale):
    """Lightning-bolt polygon centred in a size x size canvas; `scale` shrinks it (maskable safe zone)."""
    pts = [(0.56, 0.10), (0.26, 0.54), (0.46, 0.54), (0.40, 0.90), (0.74, 0.44), (0.54, 0.44), (0.62, 0.10)]
    cx = cy = 0.5
    return [((cx + (x - cx) * scale) * size, (cy + (y - cy) * scale) * size) for x, y in pts]


def render(size, rounded=True, scale=1.0):
    ss = 4  # supersample for smooth edges
    big = size * ss
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if rounded:
        d.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * 0.22), fill=BG)
    else:
        d.rectangle([0, 0, big, big], fill=BG)  # maskable: full bleed, OS applies its own mask
    d.polygon(bolt_points(big, scale), fill=ACCENT)
    return img.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    render(192).save(os.path.join(OUT, "icon-192.png"))
    render(512).save(os.path.join(OUT, "icon-512.png"))
    render(512, rounded=False, scale=0.62).save(os.path.join(OUT, "icon-maskable-512.png"))
    render(180, rounded=False, scale=0.8).convert("RGB").save(os.path.join(OUT, "apple-touch-icon.png"))
    render(32).save(os.path.join(OUT, "favicon-32.png"))
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
