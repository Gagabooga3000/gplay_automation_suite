from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw, ImageTk

from .theme import StyleManager


class IconStore:
    """Cached line-style icons rendered via Pillow for DPI-friendly Tk usage."""

    def __init__(self) -> None:
        self._cache: dict[tuple[Any, ...], ImageTk.PhotoImage] = {}
        self._refs: list[ImageTk.PhotoImage] = []

    def get(self, name: str, *, size: int = 18, color: str | None = None) -> ImageTk.PhotoImage:
        fill = color or StyleManager.TEXT_SECONDARY
        key = (name, size, fill)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        image = self._draw(name, size, fill)
        photo = ImageTk.PhotoImage(image)
        self._cache[key] = photo
        self._refs.append(photo)
        return photo

    def _draw(self, name: str, size: int, color: str) -> Image.Image:
        scale = 4
        canvas = size * scale
        img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        stroke = max(scale + 1, int(1.85 * scale))
        pad = int(canvas * 0.14)
        drawer = getattr(self, f"_icon_{name}", None)
        if drawer is None:
            drawer = self._icon_dot
        drawer(draw, canvas, pad, stroke, color)
        return img.resize((size, size), Image.Resampling.LANCZOS)

    @staticmethod
    def _line(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], stroke: int, color: str) -> None:
        draw.line(points, fill=color, width=stroke, joint="curve")

    @staticmethod
    def _icon_dot(draw: ImageDraw.ImageDraw, size: int, pad: int, stroke: int, color: str) -> None:
        c = size // 2
        r = size // 8
        draw.ellipse((c - r, c - r, c + r, c + r), fill=color)

    def _icon_dashboard(self, draw, size, pad, stroke, color) -> None:
        gap = stroke
        mid = size // 2
        draw.rounded_rectangle((pad, pad, mid - gap, mid - gap), radius=stroke * 2, outline=color, width=stroke)
        draw.rounded_rectangle((mid + gap, pad, size - pad, mid - gap), radius=stroke * 2, outline=color, width=stroke)
        draw.rounded_rectangle((pad, mid + gap, mid - gap, size - pad), radius=stroke * 2, outline=color, width=stroke)
        draw.rounded_rectangle((mid + gap, mid + gap, size - pad, size - pad), radius=stroke * 2, outline=color, width=stroke)

    def _icon_consoles(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad, pad + stroke, size - pad, size - pad - stroke), radius=stroke * 2, outline=color, width=stroke)
        self._line(draw, [(pad + stroke * 2, size // 2), (size - pad - stroke * 2, size // 2)], stroke, color)
        self._line(draw, [(size // 2, pad + stroke * 3), (size // 2, size - pad - stroke * 3)], max(1, stroke - 1), color)

    def _icon_statistics(self, draw, size, pad, stroke, color) -> None:
        base = size - pad
        bars = [
            (pad, base - size * 0.28, pad + size * 0.16, base),
            (pad + size * 0.28, base - size * 0.48, pad + size * 0.44, base),
            (pad + size * 0.56, base - size * 0.7, pad + size * 0.72, base),
        ]
        for box in bars:
            draw.rounded_rectangle(box, radius=stroke, fill=color)

    def _icon_automation(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.28
        points = [
            (c - r * 0.55, c - r * 0.85),
            (c - r * 0.55, c + r * 0.85),
            (c + r * 0.95, c),
        ]
        draw.polygon(points, outline=color, fill=color)

    def _icon_import(self, draw, size, pad, stroke, color) -> None:
        mid = size // 2
        self._line(draw, [(mid, pad), (mid, size - pad - stroke)], stroke, color)
        self._line(draw, [(pad + stroke, mid), (size - pad - stroke, mid)], stroke, color)
        arrow = [
            (mid - size * 0.18, size - pad - size * 0.22),
            (mid, size - pad),
            (mid + size * 0.18, size - pad - size * 0.22),
        ]
        self._line(draw, arrow, stroke, color)

    def _icon_logs(self, draw, size, pad, stroke, color) -> None:
        for i in range(3):
            y = pad + i * (size - 2 * pad) / 2.2
            self._line(draw, [(pad, y), (size - pad, y)], stroke, color)

    def _icon_settings(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.18
        R = size * 0.34
        draw.ellipse((c - r, c - r, c + r, c + r), outline=color, width=stroke)
        for i in range(8):
            angle = i * math.pi / 4
            x1 = c + math.cos(angle) * (r + stroke)
            y1 = c + math.sin(angle) * (r + stroke)
            x2 = c + math.cos(angle) * R
            y2 = c + math.sin(angle) * R
            self._line(draw, [(x1, y1), (x2, y2)], stroke, color)

    def _icon_farm(self, draw, size, pad, stroke, color) -> None:
        # sprout / farm mark
        mid = size / 2
        self._line(draw, [(mid, size - pad), (mid, pad + size * 0.35)], stroke, color)
        draw.arc(
            [pad, pad, mid + stroke, mid + stroke],
            start=200,
            end=40,
            fill=color,
            width=stroke,
        )
        draw.arc(
            [mid - stroke, pad, size - pad, mid + stroke],
            start=140,
            end=340,
            fill=color,
            width=stroke,
        )

    def _icon_report(self, draw, size, pad, stroke, color) -> None:
        # clipboard / report sheet
        draw.rounded_rectangle([pad + 2, pad, size - pad - 2, size - pad], radius=stroke, outline=color, width=stroke)
        clip_top = pad - stroke // 2
        draw.rounded_rectangle([pad + size // 4, clip_top, size - pad - size // 4, pad + stroke * 2], radius=stroke, outline=color, width=stroke)
        y1 = pad + size // 3
        y2 = pad + size // 2
        y3 = pad + (size * 2) // 3
        for y in (y1, y2, y3):
            draw.line([pad + stroke * 2, y, size - pad - stroke * 2, y], fill=color, width=max(1, stroke - 1))

    def _icon_search(self, draw, size, pad, stroke, color) -> None:
        c = size * 0.42
        r = size * 0.22
        draw.ellipse((c - r, c - r, c + r, c + r), outline=color, width=stroke)
        self._line(draw, [(c + r * 0.7, c + r * 0.7), (size - pad, size - pad)], stroke, color)

    def _icon_filter(self, draw, size, pad, stroke, color) -> None:
        self._line(draw, [(pad, pad + stroke), (size - pad, pad + stroke)], stroke, color)
        self._line(draw, [(pad + size * 0.15, size / 2), (size - pad - size * 0.15, size / 2)], stroke, color)
        self._line(draw, [(pad + size * 0.3, size - pad - stroke), (size - pad - size * 0.3, size - pad - stroke)], stroke, color)

    def _icon_upload(self, draw, size, pad, stroke, color) -> None:
        mid = size // 2
        self._line(draw, [(mid, size - pad), (mid, pad + stroke * 2)], stroke, color)
        self._line(draw, [(mid - size * 0.2, pad + size * 0.32), (mid, pad + stroke), (mid + size * 0.2, pad + size * 0.32)], stroke, color)
        self._line(draw, [(pad, size - pad), (size - pad, size - pad)], stroke, color)

    def _icon_download(self, draw, size, pad, stroke, color) -> None:
        mid = size // 2
        self._line(draw, [(mid, pad), (mid, size - pad - stroke * 2)], stroke, color)
        self._line(draw, [(mid - size * 0.2, size - pad - size * 0.32), (mid, size - pad), (mid + size * 0.2, size - pad - size * 0.32)], stroke, color)
        self._line(draw, [(pad, size - pad), (size - pad, size - pad)], stroke, color)

    def _icon_refresh(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.28
        bbox = (c - r, c - r, c + r, c + r)
        draw.arc(bbox, start=40, end=300, fill=color, width=stroke)
        tip_x = c + r * math.cos(math.radians(40))
        tip_y = c + r * math.sin(math.radians(40))
        draw.polygon(
            [
                (tip_x, tip_y),
                (tip_x - stroke * 2, tip_y - stroke * 3),
                (tip_x + stroke * 2.5, tip_y - stroke),
            ],
            fill=color,
        )

    def _icon_play(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.28
        draw.polygon(
            [(c - r * 0.5, c - r), (c - r * 0.5, c + r), (c + r, c)],
            fill=color,
        )

    def _icon_stop(self, draw, size, pad, stroke, color) -> None:
        m = size * 0.28
        draw.rounded_rectangle((m, m, size - m, size - m), radius=stroke, fill=color)

    def _icon_check(self, draw, size, pad, stroke, color) -> None:
        points = [
            (pad + size * 0.08, size * 0.52),
            (size * 0.4, size - pad - size * 0.08),
            (size - pad, pad + size * 0.18),
        ]
        self._line(draw, points, stroke + 1, color)

    def _icon_error(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.32
        draw.ellipse((c - r, c - r, c + r, c + r), outline=color, width=stroke)
        self._line(draw, [(c, c - r * 0.45), (c, c + r * 0.05)], stroke, color)
        draw.ellipse((c - stroke, c + r * 0.28 - stroke, c + stroke, c + r * 0.28 + stroke), fill=color)

    def _icon_warning(self, draw, size, pad, stroke, color) -> None:
        top = pad
        bot = size - pad
        left = pad
        right = size - pad
        mid = size / 2
        draw.polygon([(mid, top), (right, bot), (left, bot)], outline=color, width=stroke)
        self._line(draw, [(mid, top + size * 0.28), (mid, bot - size * 0.28)], stroke, color)
        draw.ellipse((mid - stroke, bot - size * 0.18 - stroke, mid + stroke, bot - size * 0.18 + stroke), fill=color)

    def _icon_file(self, draw, size, pad, stroke, color) -> None:
        fold = size * 0.28
        pts = [
            (pad + stroke, pad),
            (size - pad - fold, pad),
            (size - pad, pad + fold),
            (size - pad, size - pad),
            (pad + stroke, size - pad),
            (pad + stroke, pad),
        ]
        self._line(draw, pts, stroke, color)
        self._line(draw, [(size - pad - fold, pad), (size - pad - fold, pad + fold), (size - pad, pad + fold)], stroke, color)

    def _icon_copy(self, draw, size, pad, stroke, color) -> None:
        offset = size * 0.18
        draw.rounded_rectangle((pad, pad + offset, size - pad - offset, size - pad), radius=stroke, outline=color, width=stroke)
        draw.rounded_rectangle((pad + offset, pad, size - pad, size - pad - offset), radius=stroke, outline=color, width=stroke)

    def _icon_external(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad, pad + size * 0.18, size - pad - size * 0.18, size - pad), radius=stroke, outline=color, width=stroke)
        self._line(draw, [(size * 0.48, size * 0.48), (size - pad, pad)], stroke, color)
        self._line(draw, [(size - pad - size * 0.22, pad), (size - pad, pad), (size - pad, pad + size * 0.22)], stroke, color)

    def _icon_calendar(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad, pad + stroke * 2, size - pad, size - pad), radius=stroke, outline=color, width=stroke)
        self._line(draw, [(pad + stroke * 2, pad), (pad + stroke * 2, pad + stroke * 4)], stroke, color)
        self._line(draw, [(size - pad - stroke * 2, pad), (size - pad - stroke * 2, pad + stroke * 4)], stroke, color)
        self._line(draw, [(pad, pad + size * 0.38), (size - pad, pad + size * 0.38)], stroke, color)

    def _icon_user(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        draw.ellipse((c - size * 0.14, pad + stroke, c + size * 0.14, pad + size * 0.38), outline=color, width=stroke)
        draw.arc((pad + stroke, size * 0.42, size - pad - stroke, size - pad), start=20, end=160, fill=color, width=stroke)

    def _icon_bell(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        draw.arc((pad + stroke, pad + stroke * 2, size - pad - stroke, size * 0.72), start=200, end=340, fill=color, width=stroke)
        self._line(draw, [(pad + stroke, size * 0.55), (size - pad - stroke, size * 0.55)], stroke, color)
        draw.arc((c - size * 0.1, size * 0.68, c + size * 0.1, size - pad), start=0, end=180, fill=color, width=stroke)

    def _icon_moon(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.3
        draw.ellipse((c - r, c - r, c + r, c + r), outline=color, width=stroke)
        draw.ellipse((c - r * 0.2, c - r * 1.05, c + r * 1.1, c + r * 0.35), fill=(0, 0, 0, 0))
        # cover part to form crescent using background-transparent erase via smaller circle
        erase = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        # Simpler crescent with two ellipses: outer outline already drawn; fill crescent via polygon approx
        draw.ellipse((c - r * 0.05, c - r * 0.85, c + r * 0.95, c + r * 0.35), fill=(0, 0, 0, 0))
        # fallback arc crescent
        draw.arc((c - r, c - r, c + r, c + r), start=70, end=290, fill=color, width=stroke + 1)

    def _icon_chevron(self, draw, size, pad, stroke, color) -> None:
        mid = size / 2
        self._line(draw, [(pad + size * 0.2, pad + size * 0.25), (mid, size / 2), (pad + size * 0.2, size - pad - size * 0.25)], stroke, color)

    def _icon_more(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        for dx in (-size * 0.22, 0, size * 0.22):
            draw.ellipse((c + dx - stroke, c - stroke, c + dx + stroke, c + stroke), fill=color)

    def _icon_chart(self, draw, size, pad, stroke, color) -> None:
        self._icon_statistics(draw, size, pad, stroke, color)

    def _icon_clock(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.32
        draw.ellipse((c - r, c - r, c + r, c + r), outline=color, width=stroke)
        self._line(draw, [(c, c), (c, c - r * 0.55)], stroke, color)
        self._line(draw, [(c, c), (c + r * 0.4, c + r * 0.15)], stroke, color)

    def _icon_edit(self, draw, size, pad, stroke, color) -> None:
        self._line(draw, [(pad, size - pad), (size * 0.42, size * 0.42)], stroke, color)
        self._line(draw, [(size * 0.42, size * 0.42), (size - pad, pad)], stroke, color)
        self._line(draw, [(size * 0.55, pad + stroke), (size - pad, pad + size * 0.28)], stroke, color)

    def _icon_trash(self, draw, size, pad, stroke, color) -> None:
        self._line(draw, [(pad + stroke, pad + size * 0.28), (size - pad - stroke, pad + size * 0.28)], stroke, color)
        self._line(draw, [(pad + size * 0.28, pad + size * 0.28), (pad + size * 0.28, size - pad)], stroke, color)
        self._line(draw, [(size - pad - size * 0.28, pad + size * 0.28), (size - pad - size * 0.28, size - pad)], stroke, color)
        self._line(draw, [(pad + size * 0.28, size - pad), (size - pad - size * 0.28, size - pad)], stroke, color)
        self._line(draw, [(size * 0.38, pad), (size * 0.62, pad)], stroke, color)

    def _icon_star(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r_out = size * 0.34
        r_in = size * 0.15
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            r = r_out if i % 2 == 0 else r_in
            pts.append((c + math.cos(ang) * r, c + math.sin(ang) * r))
        pts.append(pts[0])
        self._line(draw, pts, stroke, color)

    def _icon_shield(self, draw, size, pad, stroke, color) -> None:
        mid = size / 2
        pts = [
            (mid, pad),
            (size - pad, pad + size * 0.18),
            (size - pad, size * 0.55),
            (mid, size - pad),
            (pad, size * 0.55),
            (pad, pad + size * 0.18),
            (mid, pad),
        ]
        self._line(draw, pts, stroke, color)

    def _icon_monitor(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad, pad, size - pad, size * 0.68), radius=stroke, outline=color, width=stroke)
        self._line(draw, [(size * 0.35, size * 0.78), (size * 0.65, size * 0.78)], stroke, color)
        self._line(draw, [(size / 2, size * 0.68), (size / 2, size * 0.78)], stroke, color)

    def _icon_question(self, draw, size, pad, stroke, color) -> None:
        c = size / 2
        r = size * 0.32
        draw.ellipse((c - r, c - r, c + r, c + r), outline=color, width=stroke)
        draw.arc((c - r * 0.4, c - r * 0.55, c + r * 0.4, c + r * 0.1), start=200, end=10, fill=color, width=stroke)
        draw.ellipse((c - stroke, c + r * 0.35 - stroke, c + stroke, c + r * 0.35 + stroke), fill=color)

    def _icon_android(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad + size * 0.12, size * 0.38, size - pad - size * 0.12, size - pad), radius=stroke * 2, outline=color, width=stroke)
        draw.arc((pad + size * 0.12, pad, size - pad - size * 0.12, size * 0.7), start=200, end=340, fill=color, width=stroke)

    def _icon_image(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad, pad, size - pad, size - pad), radius=stroke, outline=color, width=stroke)
        draw.ellipse((pad + size * 0.15, pad + size * 0.15, pad + size * 0.35, pad + size * 0.35), outline=color, width=stroke)
        self._line(draw, [(pad + size * 0.12, size - pad - size * 0.18), (size * 0.45, size * 0.55), (size - pad, size - pad - size * 0.1)], stroke, color)

    def _icon_gallery(self, draw, size, pad, stroke, color) -> None:
        draw.rounded_rectangle((pad + size * 0.12, pad, size - pad, size - pad - size * 0.12), radius=stroke, outline=color, width=stroke)
        draw.rounded_rectangle((pad, pad + size * 0.12, size - pad - size * 0.12, size - pad), radius=stroke, outline=color, width=stroke)

    def _icon_html(self, draw, size, pad, stroke, color) -> None:
        self._icon_file(draw, size, pad, stroke, color)
        self._line(draw, [(pad + size * 0.28, size * 0.55), (pad + size * 0.4, size * 0.68), (pad + size * 0.28, size * 0.8)], max(1, stroke - 1), color)
        self._line(draw, [(size - pad - size * 0.28, size * 0.55), (size - pad - size * 0.4, size * 0.68), (size - pad - size * 0.28, size * 0.8)], max(1, stroke - 1), color)

    def _icon_cloud(self, draw, size, pad, stroke, color) -> None:
        draw.ellipse((pad, size * 0.38, pad + size * 0.42, size - pad), outline=color, width=stroke)
        draw.ellipse((size * 0.28, pad + size * 0.12, size - pad, size * 0.72), outline=color, width=stroke)
        self._line(draw, [(pad + size * 0.2, size - pad), (size - pad - size * 0.15, size - pad)], stroke, color)


class IconRegistry(IconStore):
    """Design-system alias for IconStore (stable get(name, size, color, state))."""

    ALIASES = {
        "import_export": "import",
        "notification": "bell",
        "delete": "trash",
        "folder": "file",
        "close": "error",
        "sort": "filter",
    }

    def get(self, name: str, *, size: int = 18, color: str | None = None, state: str | None = None) -> ImageTk.PhotoImage:
        _ = state  # reserved for disabled/hover variants
        return super().get(self.ALIASES.get(name, name), size=size, color=color)


# Module-level singleton for convenience; AppChecker keeps its own copy too.
ICONS = IconRegistry()