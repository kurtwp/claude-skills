"""Make the starter presenter PNGs from draw_starter.py's SVGs: python3 render_starter.py (needs google-chrome and Pillow).

Pictures of one pose (closed, -mid and -open mouth) are cut to the same box, so a talking
character does not jump about; each gets a light halo so it shows on dark screens too.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
OUT = HERE / "starter"


def render(svg, png):
    subprocess.run(["google-chrome", "--headless=new", "--hide-scrollbars", "--disable-gpu",
                    f"--screenshot={png}", "--window-size=960,1500", "--default-background-color=00000000",
                    "--force-device-scale-factor=1", svg.as_uri()], check=True, capture_output=True)
    return Image.open(png).convert("RGBA")


def finish(im, out):
    im = im.resize((round(im.width / 2), round(im.height / 2)), Image.LANCZOS)  # drawn at twice the size
    pad = 8
    big = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad))
    big.paste(im, (pad, pad))
    halo = big.getchannel("A").point(lambda a: 255 if a > 40 else 0).filter(ImageFilter.MaxFilter(11))
    under = Image.new("RGBA", big.size, (255, 255, 255, 0))
    under.putalpha(halo.point(lambda a: int(a * 0.85)))
    under.alpha_composite(big)
    under.quantize(64, method=Image.Quantize.FASTOCTREE).save(out, optimize=True)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        subprocess.run([sys.executable, str(HERE / "draw_starter.py"), str(tmp)], check=True)
        groups = {}
        for svg in sorted(tmp.glob("presenter-*.svg")):  # the helper pictures are kept as they are
            stem = svg.stem.removesuffix("-mid").removesuffix("-open")
            groups.setdefault(stem, []).append(svg)
        for stem, svgs in groups.items():
            pictures = {svg.stem: render(svg, tmp / f"{svg.stem}.png") for svg in svgs}
            boxes = [im.getchannel("A").getbbox() for im in pictures.values()]
            box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
            for name, im in pictures.items():
                finish(im.crop(box), OUT / f"{name}.png")
            print(stem, len(pictures))


if __name__ == "__main__":
    main()
