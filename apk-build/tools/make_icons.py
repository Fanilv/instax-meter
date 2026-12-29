"""由 www/icon-512.png 生成 apk-build/res 下的启动图标。

- mipmap-*/ic_launcher.png       传统方形图标（各密度）
- mipmap-*/ic_launcher_round.png 圆形裁切图标
- mipmap-*/ic_launcher_foreground.png  自适应图标前景（白色靶环，透明底）
- mipmap-anydpi-v26/ic_launcher(.xml|_round.xml) 自适应图标描述
"""

import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "..", "www", "icon-512.png")
RES = os.path.join(ROOT, "res")

DENSITIES = {
    "mdpi": 1,
    "hdpi": 1.5,
    "xhdpi": 2,
    "xxhdpi": 3,
    "xxxhdpi": 4,
}

# 自适应图标：108dp 画布，前景可见区约 72dp
ADAPTIVE_DP = 108
LEGACY_DP = 48


def rounded_icon(src, size):
    img = src.convert("RGBA").resize((size, size), Image.LANCZOS)
    # 加圆角遮罩，贴近 iOS 图标观感
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size * 4 - 1, size * 4 - 1], radius=int(size * 4 * 0.225), fill=255
    )
    mask = mask.resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def round_icon(src, size):
    img = src.convert("RGBA").resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size * 4 - 1, size * 4 - 1], fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def foreground(src, size):
    """把图标里的白色靶环抠出来，放到透明画布中间（占 62%），作自适应前景。

    只保留"白色"像素：用最小通道值当 alpha（蓝色底面 r 很低 → 全透明；
    白色环 r=g=b=255 → 全不透明；抗锯齿过渡自然）。"""
    img = src.convert("RGBA").resize((size, size), Image.LANCZOS)
    src_px = img.load()
    ring = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out_px = ring.load()
    for y in range(size):
        for x in range(size):
            r, g, b, _ = src_px[x, y]
            lo = min(r, g, b)
            if lo <= 110:
                continue
            alpha = int(min(255, (lo - 110) * 255 // (255 - 110)))
            out_px[x, y] = (255, 255, 255, alpha)
    inner = int(size * 0.62)
    scaled = ring.resize((inner, inner), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    off = (size - inner) // 2
    canvas.paste(scaled, (off, off), scaled)
    return canvas


def main():
    src = Image.open(SRC)
    for name, scale in DENSITIES.items():
        d = os.path.join(RES, "mipmap-" + name)
        os.makedirs(d, exist_ok=True)
        legacy_px = int(LEGACY_DP * scale)
        rounded_icon(src, legacy_px).save(os.path.join(d, "ic_launcher.png"))
        round_icon(src, legacy_px).save(os.path.join(d, "ic_launcher_round.png"))
        fg_px = int(ADAPTIVE_DP * scale)
        foreground(src, fg_px).save(os.path.join(d, "ic_launcher_foreground.png"))
    print("icons written to", RES)


if __name__ == "__main__":
    main()
