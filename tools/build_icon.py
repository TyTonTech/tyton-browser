"""Builds assets/icon.ico from a square 1024 px picture of the TyTon bot.

    python -I tools/build_icon.py tyton_bot_icon_1024.png assets/icon.ico

Large sizes show the whole head; small ones zoom in on the face so it stays readable.
Needs Pillow.
"""
import sys

from PIL import Image, ImageDraw, ImageEnhance

HEAD = (140, 85, 880, 825)
FACE = (240, 275, 690, 725)
SIZES = {256: HEAD, 128: HEAD, 64: HEAD, 48: HEAD, 40: FACE, 32: FACE, 24: FACE, 20: FACE, 16: FACE}
CORNER = 0.2  # corner radius, as a share of the width


def render(picture, size, box):
    icon = picture.crop(box)
    icon = ImageEnhance.Brightness(icon).enhance(1.35 if box is HEAD else 1.5)
    icon = icon.resize((size, size), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (1024, 1024), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 1023, 1023), 1024 * CORNER, fill=255)
    icon.putalpha(mask.resize((size, size), Image.LANCZOS))
    return icon


def main():
    source, target = sys.argv[1:]
    picture = Image.open(source).convert("RGB")
    icons = [render(picture, size, box) for size, box in SIZES.items()]
    icons[0].save(target, sizes=[i.size for i in icons], append_images=icons[1:], bitmap_format="bmp")


main()
