"""生成 BiliKB 品牌图标（PNG + 多尺寸 ICO）。

设计：深蓝渐变圆角方块 + 白色打开的书 + 薄荷绿播放按钮，
表达“课程 / 知识库 / 视频学习”。16px 下仍能辨认书与播放键。

开发依赖：Pillow（仅生成图标时需要，运行 UI 不需要）。
用法：python scripts/make_icon.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

S = 2048  # 超采样尺寸，最终输出 1024
OUT = 1024
RADIUS = 440
RESAMPLE = getattr(getattr(Image, "Resampling", Image), "LANCZOS")


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def make_gradient() -> Image.Image:
    top_left = (76, 141, 255)
    bottom_right = (16, 24, 40)
    image = Image.new("RGB", (S, S))
    draw = ImageDraw.Draw(image)
    for index in range(2 * S):
        t = min(1.0, index / (2 * S))
        color = lerp(top_left, bottom_right, t)
        draw.line([(index, 0), (0, index)], fill=color, width=2)
    return image


def draw_icon() -> Image.Image:
    gradient = make_gradient().convert("RGBA")
    mask = rounded_mask(S, RADIUS)
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    canvas.paste(gradient, (0, 0), mask)

    draw = ImageDraw.Draw(canvas, "RGBA")

    # 内层柔光边框
    draw.rounded_rectangle(
        [36, 36, S - 37, S - 37],
        radius=RADIUS - 24,
        outline=(255, 255, 255, 44),
        width=10,
    )

    # 书本底部阴影
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.ellipse([360, 1480, 1688, 1700], fill=(0, 0, 0, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(46))
    canvas.alpha_composite(shadow)

    # 左右两页（白色），略微不对称，像一本打开的书
    left_page = [(1016, 840), (430, 940), (352, 1450), (1016, 1572)]
    right_page = [(1032, 840), (1618, 940), (1696, 1450), (1032, 1572)]
    page_edge = (214, 228, 250, 255)
    draw.polygon([(x, y + 18) for x, y in left_page], fill=page_edge)
    draw.polygon([(x, y + 18) for x, y in right_page], fill=page_edge)
    draw.polygon(left_page, fill=(255, 255, 255, 255))
    draw.polygon(right_page, fill=(255, 255, 255, 255))

    # 书脊
    draw.line([(1024, 846), (1024, 1562)], fill=(203, 219, 245, 255), width=14)

    # 书页上的淡淡横线，增加“知识”感（缩到 16px 会自然消失）
    for offset in range(0, 3):
        y = 1060 + offset * 110
        draw.line([(500, y), (930, y - 20)], fill=(203, 219, 245, 130), width=12)
        draw.line([(1118, y - 20), (1548, y)], fill=(203, 219, 245, 130), width=12)

    # 薄荷绿播放按钮
    center = (1024, 1202)
    radius = 224
    draw.ellipse(
        [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius],
        fill=(18, 183, 106, 255),
    )
    draw.ellipse(
        [center[0] - radius + 14, center[1] - radius + 14, center[0] + radius - 14, center[1] + radius - 14],
        outline=(167, 243, 208, 190),
        width=8,
    )
    triangle = [(center[0] - 66, center[1] - 100), (center[0] - 66, center[1] + 100), (center[0] + 112, center[1])]
    draw.polygon(triangle, fill=(255, 255, 255, 255))

    # 右上角小星光，代表“知识提炼”
    def star(cx, cy, outer, inner, color):
        points = []
        for i in range(8):
            angle = math.radians(-90 + i * 45)
            r = outer if i % 2 == 0 else inner
            points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
        draw.polygon(points, fill=color)

    star(1580, 560, 74, 24, (167, 243, 208, 235))
    star(1680, 700, 38, 12, (255, 255, 255, 190))

    return canvas.resize((OUT, OUT), RESAMPLE)


def main() -> int:
    icon = draw_icon()
    png = ASSETS / "bilikb-icon.png"
    ico = ASSETS / "bilikb.ico"
    icon.save(png, "PNG")
    icon.save(ico, "ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    # 额外保存 256px，便于文档预览
    icon.resize((256, 256), RESAMPLE).save(ASSETS / "bilikb-icon-256.png", "PNG")
    print(f"created {png}")
    print(f"created {ico}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
