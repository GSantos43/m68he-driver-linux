"""Generate original M68 HE Control brand icon assets (SVG, PNG, ICO)."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT / "src" / "m68he" / "assets"
PACKAGING_DIR = ROOT / "packaging"

SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#141c2f"/>
      <stop offset="55%" stop-color="#0b101d"/>
      <stop offset="100%" stop-color="#070a12"/>
    </linearGradient>
    <linearGradient id="border" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#3ddc97" stop-opacity="0.75"/>
      <stop offset="50%" stop-color="#334155" stop-opacity="0.7"/>
      <stop offset="100%" stop-color="#38bdf8" stop-opacity="0.65"/>
    </linearGradient>
    <linearGradient id="cap" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#252f44"/>
      <stop offset="100%" stop-color="#141a28"/>
    </linearGradient>
    <linearGradient id="beam" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#2dd4bf"/>
      <stop offset="50%" stop-color="#3ddc97"/>
      <stop offset="100%" stop-color="#38bdf8"/>
    </linearGradient>
  </defs>
  <!-- Outer rounded tile -->
  <rect x="10" y="10" width="236" height="236" rx="52" fill="url(#bg)" stroke="url(#border)" stroke-width="4"/>
  <!-- Subtle Hall-effect magnetic arcs -->
  <path d="M 60 176 Q 128 214 196 176" fill="none" stroke="#38bdf8" stroke-opacity="0.35" stroke-width="4" stroke-linecap="round"/>
  <path d="M 78 192 Q 128 220 178 192" fill="none" stroke="#3ddc97" stroke-opacity="0.45" stroke-width="3.5" stroke-linecap="round"/>
  <!-- Stylized keycap base (bevel) -->
  <rect x="46" y="48" width="164" height="114" rx="22" fill="#0d121f" stroke="#2d3a52" stroke-width="3"/>
  <!-- Keycap top surface -->
  <rect x="56" y="54" width="144" height="94" rx="16" fill="url(#cap)" stroke="#475569" stroke-width="2.5"/>
  <!-- M68 geometric monogram inside keycap -->
  <path d="M 80 120 L 80 82 L 98 104 L 116 82 L 116 120" fill="none" stroke="#f1f5f9" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
  <!-- Minimalist 68 indicator bars (precision actuation) -->
  <rect x="134" y="80" width="44" height="10" rx="5" fill="#94a3b8"/>
  <rect x="134" y="99" width="32" height="10" rx="5" fill="#3ddc97"/>
  <rect x="134" y="118" width="44" height="10" rx="5" fill="#38bdf8"/>
  <!-- Glowing actuation threshold beam below keycap -->
  <rect x="64" y="156" width="128" height="7" rx="3.5" fill="url(#beam)"/>
</svg>
"""


def render_png(size: int = 1024) -> Image.Image:
    """Render high-resolution anti-aliased brand icon via supersampling."""
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def px(v: float) -> int:
        return round(v * s / 256.0)

    # Outer tile gradient background
    bg = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(bg)
    for y in range(s):
        t = y / max(1, s - 1)
        r = int(20 * (1 - t) + 7 * t)
        g = int(28 * (1 - t) + 10 * t)
        b = int(47 * (1 - t) + 18 * t)
        bg_draw.line([(0, y), (s, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (s, s), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([px(10), px(10), px(246), px(246)], radius=px(52), fill=255)
    img.paste(bg, (0, 0), mask)

    # Subtle glow behind beam
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.rounded_rectangle([px(56), px(148), px(200), px(174)], radius=px(12), fill=(61, 220, 151, 130))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=px(12)))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # Outer border
    draw.rounded_rectangle(
        [px(10), px(10), px(246), px(246)],
        radius=px(52),
        outline=(59, 130, 146, 200),
        width=max(2, px(4)),
    )

    # Concentric magnetic Hall-effect field arcs (parallel, non-crossing)
    draw.arc([px(54), px(136), px(202), px(206)], start=22, end=158, fill=(56, 189, 248, 130), width=max(2, px(4)))
    draw.arc([px(72), px(152), px(184), px(220)], start=26, end=154, fill=(61, 220, 151, 165), width=max(2, px(3.5)))

    # Keycap bevel
    draw.rounded_rectangle(
        [px(46), px(46), px(210), px(160)],
        radius=px(22),
        fill=(13, 18, 31, 255),
        outline=(45, 58, 82, 255),
        width=max(2, px(3)),
    )
    # Keycap top surface
    draw.rounded_rectangle(
        [px(56), px(52), px(200), px(146)],
        radius=px(16),
        fill=(30, 39, 58, 255),
        outline=(78, 94, 122, 255),
        width=max(2, px(2.5)),
    )
    # Subtle top specular highlight on keycap
    draw.line([(px(78), px(55)), (px(178), px(55))], fill=(148, 163, 184, 55), width=max(1, px(2)))

    # Geometric "M" stroke
    m_pts = [(px(80), px(120)), (px(80), px(82)), (px(98), px(104)), (px(116), px(82)), (px(116), px(120))]
    stroke_w = max(3, px(9))
    draw.line(m_pts, fill=(241, 245, 249, 255), width=stroke_w, joint="curve")
    r_cap = stroke_w // 2
    for pt in m_pts:
        draw.ellipse([pt[0] - r_cap, pt[1] - r_cap, pt[0] + r_cap, pt[1] + r_cap], fill=(241, 245, 249, 255))

    # Three precision actuation level bars
    draw.rounded_rectangle([px(134), px(80), px(178), px(90)], radius=px(5), fill=(148, 163, 184, 255))
    draw.rounded_rectangle([px(134), px(99), px(166), px(109)], radius=px(5), fill=(61, 220, 151, 255))
    draw.rounded_rectangle([px(134), px(118), px(178), px(128)], radius=px(5), fill=(56, 189, 248, 255))

    # Actuation beam below keycap
    draw.rounded_rectangle([px(64), px(156), px(192), px(163)], radius=px(3.5), fill=(61, 220, 151, 255))

    return img


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    PACKAGING_DIR.mkdir(parents=True, exist_ok=True)

    svg_path = ASSETS_DIR / "m68he-control.svg"
    svg_path.write_text(SVG_CONTENT.strip() + "\n", encoding="utf-8")

    master = render_png(1024)
    png_256 = master.resize((256, 256), Image.Resampling.LANCZOS)
    png_path = ASSETS_DIR / "m68he-control.png"
    png_256.save(png_path, format="PNG")

    ico_path = PACKAGING_DIR / "m68he-control.ico"
    master.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated: {svg_path}, {png_path}, {ico_path}")


if __name__ == "__main__":
    main()
