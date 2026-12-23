"""iOS icon PNGs from Android icons."""
import io

SIZES = {"Icon60@2x.png": 120, "Icon60@3x.png": 180, "Icon76@2x~ipad.png": 152,
         "Icon83.5@2x~ipad.png": 167, "Icon40@2x.png": 80, "Icon40@3x.png": 120,
         "Icon29@2x.png": 58, "Icon29@3x.png": 87}


def _open(data):
    from PIL import Image
    return Image.open(io.BytesIO(data)).convert("RGBA")


def _flatten(img, bg=(255, 255, 255, 255)):
    from PIL import Image
    base = Image.new("RGBA", img.size, bg)
    base.alpha_composite(img)
    return base.convert("RGB")


def master(candidates, label):
    """One 512px RGB image. Candidates that can't be decoded are skipped."""
    from PIL import Image, ImageDraw, ImageFont
    for c in candidates:
        try:
            if c[0] == "bitmap":
                img = _open(c[1])
                if min(img.size) < 48:
                    continue
                side = max(img.size)
                sq = Image.new("RGBA", (side, side))
                sq.alpha_composite(img, ((side - img.width) // 2, (side - img.height) // 2))
                return _flatten(sq.resize((512, 512), Image.LANCZOS))
            _, bg, fg = c
            size = 768   # adaptive layers are 108dp with the middle 72dp visible
            if isinstance(bg, int):
                base = Image.new("RGBA", (size, size),
                                 ((bg >> 16) & 255, (bg >> 8) & 255, bg & 255, 255))
            else:
                base = Image.new("RGBA", (size, size), (255, 255, 255, 255))
                base.alpha_composite(_open(bg).resize((size, size), Image.LANCZOS))
            base.alpha_composite(_open(fg).resize((size, size), Image.LANCZOS))
            return base.crop((128, 128, 640, 640)).convert("RGB")
        except Exception:
            continue
    img = Image.new("RGB", (512, 512), (54, 97, 160))
    draw = ImageDraw.Draw(img)
    letter = next((ch for ch in label if ch.isalnum()), "A").upper()
    draw.text((256, 256), letter, fill="white", anchor="mm", font=ImageFont.load_default(300))
    return img


def render(candidates, label):
    from PIL import Image
    src, out = master(candidates, label), {}
    for name, px in SIZES.items():
        buf = io.BytesIO()
        src.resize((px, px), Image.LANCZOS).save(buf, "PNG")
        out[name] = buf.getvalue()
    return out
