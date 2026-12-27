"""Generate the Node Marks store feature image at exactly 310x175 px.

Rendered at 4x supersampling and downscaled with Lanczos for crisp edges.
Run with the system Python (Pillow):  python tools/make_store_feature.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
S = 4  # supersampling factor
W, H = 310 * S, 175 * S

BG_TOP = (34, 34, 34)
BG_BOTTOM = (15, 15, 15)
GREEN = (142, 224, 65)
GREEN_DARK = (26, 26, 26)
WHITE = (245, 245, 245)
GREY = (205, 205, 205)
GREY_DIM = (140, 140, 140)
CARD = (36, 36, 36)
CARD_EDGE = (74, 74, 74)
PANEL = (46, 46, 46)
NODE_FILL = (38, 38, 38)

FONT_DIR = Path(r"C:\Windows\Fonts")


def font(name: str, size_px: int) -> ImageFont.FreeTypeFont:
    """Load a Segoe UI face at a size given in final (unsupersampled) px."""
    return ImageFont.truetype(str(FONT_DIR / name), size_px * S)


def px(value: float) -> int:
    return int(round(value * S))


def gradient() -> Image.Image:
    """Vertical charcoal gradient for the background."""
    img = Image.new("RGB", (W, H))
    top, bottom = img.getpixel((0, 0)), None
    for y in range(H):
        t = y / max(H - 1, 1)
        row = tuple(int(top[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
        ImageDraw.Draw(img).line([(0, y), (W, y)], fill=row)
    return img.convert("RGBA")


def dot_grid(base: Image.Image) -> None:
    """Faint node-editor dot grid over the background."""
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    step, radius = px(15), max(1, px(0.8))
    for x in range(px(10), W, step):
        for y in range(px(10), H, step):
            d.ellipse([x - radius, y - radius, x + radius, y + radius],
                      fill=(255, 255, 255, 16))
    base.alpha_composite(overlay)


def green_glow(base: Image.Image) -> None:
    """Soft green halo behind the editor card, upper right."""
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse([px(150), px(-70), px(370), px(90)], fill=(142, 224, 65, 38))
    overlay = overlay.filter(ImageFilter.GaussianBlur(px(28)))
    base.alpha_composite(overlay)


def draw_icon(base: Image.Image) -> None:
    """Vector brand mark: two bookmarks with a switch arrow, in brand green."""
    d = ImageDraw.Draw(base)
    top = [(px(16), px(16)), (px(34), px(16)), (px(34), px(31)),
           (px(25), px(25.5)), (px(16), px(31))]
    bottom = [(px(20), px(34)), (px(38), px(34)), (px(38), px(49)),
              (px(29), px(43.5)), (px(20), px(49))]
    d.polygon(top, fill=GREEN)
    d.polygon(bottom, fill=GREEN)
    # Switch arrow: down the right side, then left into the lower bookmark.
    d.line([(px(41), px(19)), (px(46), px(19)), (px(46), px(43)), (px(41), px(43))],
           fill=GREEN, width=max(2, px(3)), joint="curve")
    d.polygon([(px(41), px(43)), (px(46), px(39.5)), (px(46), px(46.5))],
              fill=GREEN)


def curve(draw: ImageDraw.ImageDraw, start, control, end, fill, width_px=1.2) -> None:
    """Quadratic bezier curve between two final-px points."""
    points = []
    for i in range(21):
        t = i / 20
        x = (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t**2 * end[0]
        y = (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t**2 * end[1]
        points.append((px(x), px(y)))
    draw.line(points, fill=fill, width=max(1, px(width_px)), joint="curve")


def pill(draw: ImageDraw.ImageDraw, box, label: str, filled: bool, size_px=7) -> None:
    """Small interface pill inside the editor mockup."""
    x0, y0, x1, y1 = (px(v) for v in box)
    if filled:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=px(5),
                               fill=GREEN, outline=GREEN)
        colour, face = GREEN_DARK, font("segoeuib.ttf", size_px)
    else:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=px(5),
                               fill=(56, 56, 56), outline=(90, 90, 90))
        colour, face = GREY, font("segoeui.ttf", size_px)
    draw.text(((x0 + x1) / 2, (y0 + y1) / 2), label, font=face, fill=colour,
              anchor="mm")


def node_box(draw: ImageDraw.ImageDraw, box, label: str, active: bool) -> None:
    """A node rectangle in the mockup, with a header rule and label."""
    x0, y0, x1, y1 = (px(v) for v in box)
    fill = (42, 52, 30) if active else NODE_FILL
    edge = GREEN if active else (84, 84, 84)
    width = max(1, px(1.4 if active else 1))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=px(4), fill=fill,
                           outline=edge, width=width)
    draw.line([(x0, y0 + px(8)), (x1, y0 + px(8))],
              fill=GREEN if active else (70, 70, 70), width=max(1, px(1)))
    draw.text((x0 + px(6), y0 + px(12)), label, font=font("segoeui.ttf", 6),
              fill=WHITE if active else GREY, anchor="la")
    # Sockets.
    draw.ellipse([x0 - px(3), (y0 + y1) / 2 - px(2), x0 + px(3), (y0 + y1) / 2 + px(2)],
                 fill=GREEN if active else (120, 120, 120))
    draw.ellipse([x1 - px(3), (y0 + y1) / 2 - px(2), x1 + px(3), (y0 + y1) / 2 + px(2)],
                 fill=GREEN if active else (120, 120, 120))


def editor_card(base: Image.Image) -> None:
    """Miniature Node Editor with the saved-view overlay strip."""
    # Soft drop shadow.
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([px(190), px(20), px(298), px(163)], radius=px(10),
                         fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(px(5)))
    base.alpha_composite(shadow)

    d = ImageDraw.Draw(base)
    card = (186, 16, 294, 159)
    d.rounded_rectangle([px(v) for v in card], radius=px(10),
                        fill=CARD, outline=CARD_EDGE, width=max(1, px(1)))

    # Title bar: window dots + editor name.
    for i in range(3):
        cx = px(194 + i * 8)
        d.ellipse([cx - px(2.5), px(21), cx + px(2.5), px(26)],
                  fill=(110, 110, 110) if i else GREEN)
    d.text((px(218), px(20)), "Node Editor", font=font("segoeui.ttf", 7),
           fill=GREY_DIM, anchor="la")

    # Saved-view overlay strip.
    d.rounded_rectangle([px(192), px(32), px(288), px(54)], radius=px(6),
                        fill=PANEL, outline=(80, 80, 80))
    pill(d, (194, 34, 224, 52), "1  Main", filled=True)
    pill(d, (226, 34, 250, 52), "2  UVs", filled=False)
    pill(d, (252, 34, 286, 52), "3  Detail", filled=False)

    # Nodes and their curves.
    curve(d, (232, 69), (238, 69), (242, 79), (130, 130, 130))
    curve(d, (232, 82), (216, 98), (210, 110), (130, 130, 130))
    curve(d, (262, 104), (262, 108), (262, 112), (130, 130, 130))
    node_box(d, (194, 56, 232, 82), "Principled", active=False)
    node_box(d, (242, 78, 284, 104), "Geometry", active=True)
    node_box(d, (194, 110, 232, 134), "Output", active=False)
    node_box(d, (242, 112, 284, 134), "UV Map", active=False)

    # Footer: how many views are saved.
    d.ellipse([px(196), px(144.5), px(200.5), px(149)], fill=GREEN)
    d.text((px(204), px(143)), "3 saved views", font=font("segoeui.ttf", 6.5),
           fill=GREY_DIM, anchor="la")


def left_column(base: Image.Image) -> None:
    """Mark, wordmark, promise, and shortcut pills."""
    draw_icon(base)
    d = ImageDraw.Draw(base)
    d.text((px(60), px(13)), "Node", font=font("segoeui.ttf", 17),
           fill=GREEN, anchor="la")
    d.text((px(60), px(30)), "Marks", font=font("segoeuib.ttf", 30),
           fill=GREEN, anchor="la")
    d.rounded_rectangle([px(16), px(68), px(50), px(72)], radius=px(2), fill=GREEN)
    d.text((px(16), px(82)), "Save views.", font=font("segoeuib.ttf", 17),
           fill=WHITE, anchor="la")
    d.text((px(16), px(104)), "Jump between trees.", font=font("segoeui.ttf", 17),
           fill=GREY, anchor="la")

    # Shortcut pills.
    for box, label, filled in (
        ((16, 132, 84, 152), "Ctrl+Alt+1", True),
        ((88, 132, 146, 152), "Ctrl+Alt+Q", False),
    ):
        x0, y0, x1, y1 = (px(v) for v in box)
        if filled:
            d.rounded_rectangle([x0, y0, x1, y1], radius=px(10), fill=GREEN)
            d.text(((x0 + x1) / 2, (y0 + y1) / 2), label,
                   font=font("segoeuib.ttf", 9), fill=GREEN_DARK, anchor="mm")
        else:
            d.rounded_rectangle([x0, y0, x1, y1], radius=px(10),
                                fill=(0, 0, 0, 0), outline=GREEN,
                                width=max(1, px(1.2)))
            d.text(((x0 + x1) / 2, (y0 + y1) / 2), label,
                   font=font("segoeui.ttf", 9), fill=GREEN, anchor="mm")


def main() -> None:
    img = gradient()
    dot_grid(img)
    green_glow(img)
    left_column(img)
    editor_card(img)
    final = img.convert("RGB").resize((310, 175), Image.LANCZOS)
    out = ROOT / "images" / "store_feature_310x175.png"
    final.save(out, optimize=True)
    print(f"Wrote {out} {final.size}")


if __name__ == "__main__":
    main()
