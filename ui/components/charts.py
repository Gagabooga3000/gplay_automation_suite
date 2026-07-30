from __future__ import annotations

import math
import tkinter as tk

from ..theme import StyleManager


class DonutChart(tk.Canvas):
    def __init__(self, parent: tk.Misc, *, size: int = 160, **kwargs) -> None:
        bg = kwargs.pop("bg", StyleManager.BG_CARD)
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, **kwargs)
        self._size = size
        self._segments: list[tuple[str, float, str]] = []
        self._center_text = ""
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_data(self, segments: list[tuple[str, float, str]], center_text: str = "") -> None:
        self._segments = segments
        self._center_text = center_text
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), self._size)
        h = max(self.winfo_height(), self._size)
        size = min(w, h)
        pad = 8
        x0, y0, x1, y1 = pad, pad, size - pad, size - pad
        total = sum(max(0.0, value) for _, value, _ in self._segments) or 1.0
        if not self._segments or total <= 0:
            self.create_oval(x0, y0, x1, y1, outline=StyleManager.BORDER, width=14)
            self.create_text(size / 2, size / 2, text=self._center_text or "Нет данных", fill=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL)
            return
        start = -90.0
        for _label, value, color in self._segments:
            extent = 360.0 * (max(0.0, value) / total)
            if extent > 0:
                self.create_arc(x0, y0, x1, y1, start=start, extent=extent, style=tk.ARC, outline=color, width=14)
            start += extent
        inner = size * 0.28
        self.create_oval(size / 2 - inner, size / 2 - inner, size / 2 + inner, size / 2 + inner, fill=StyleManager.BG_CARD, outline="")
        self.create_text(size / 2, size / 2, text=self._center_text, fill=StyleManager.TEXT, font=("Segoe UI", 12, "bold"))


class LineChart(tk.Canvas):
    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        bg = kwargs.pop("bg", StyleManager.BG_CARD)
        super().__init__(parent, bg=bg, highlightthickness=0, **kwargs)
        self._series: list[tuple[str, list[float], str]] = []
        self._labels: list[str] = []
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_data(self, labels: list[str], series: list[tuple[str, list[float], str]]) -> None:
        self._labels = labels
        self._series = series
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 60 or height < 60:
            return
        left, right, top, bottom = 36, width - 12, 16, height - 32
        self.create_line(left, bottom, right, bottom, fill=StyleManager.BORDER)
        self.create_line(left, top, left, bottom, fill=StyleManager.BORDER)
        values = [v for _, points, _ in self._series for v in points]
        if not values:
            self.create_text(width / 2, height / 2, text="Нет данных", fill=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL)
            return
        maximum = max(values) or 1
        count = max(len(self._labels), max((len(points) for _, points, _ in self._series), default=1), 1)
        for _name, points, color in self._series:
            coords: list[float] = []
            for index, value in enumerate(points):
                x = left + (right - left) * index / max(1, count - 1)
                y = bottom - (bottom - top) * value / maximum
                coords.extend((x, y))
            if len(coords) >= 4:
                self.create_line(*coords, fill=color, width=2, smooth=True)
                # area fill lightly
                area = coords + [left + (right - left) * (len(points) - 1) / max(1, count - 1), bottom, left, bottom]
                try:
                    self.create_polygon(*area, fill=color, outline="", stipple="gray50")
                except tk.TclError:
                    pass
            elif len(coords) == 2:
                self.create_oval(coords[0] - 3, coords[1] - 3, coords[0] + 3, coords[1] + 3, fill=color, outline="")
        for index, label in enumerate(self._labels):
            if count <= 1:
                x = (left + right) / 2
            else:
                x = left + (right - left) * index / max(1, count - 1)
            if index % max(1, count // 6) == 0 or index == count - 1:
                self.create_text(x, bottom + 14, text=label, fill=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY)


class BarChart(tk.Canvas):
    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        bg = kwargs.pop("bg", StyleManager.BG_CARD)
        super().__init__(parent, bg=bg, highlightthickness=0, **kwargs)
        self._groups: list[str] = []
        self._series: list[tuple[str, list[float], str]] = []
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_data(self, groups: list[str], series: list[tuple[str, list[float], str]]) -> None:
        self._groups = groups
        self._series = series
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 60 or height < 60:
            return
        left, right, top, bottom = 36, width - 12, 16, height - 36
        self.create_line(left, bottom, right, bottom, fill=StyleManager.BORDER)
        values = [v for _, points, _ in self._series for v in points]
        if not self._groups or not values:
            self.create_text(width / 2, height / 2, text="Нет данных", fill=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL)
            return
        maximum = max(values) or 1
        group_count = len(self._groups)
        series_count = max(1, len(self._series))
        group_width = (right - left) / group_count
        bar_width = max(4, group_width / (series_count + 1.5))
        for g_index, label in enumerate(self._groups):
            for s_index, (_name, points, color) in enumerate(self._series):
                value = points[g_index] if g_index < len(points) else 0
                x0 = left + g_index * group_width + (s_index + 0.5) * bar_width
                y1 = bottom
                y0 = bottom - (bottom - top) * value / maximum
                self.create_rectangle(x0, y0, x0 + bar_width * 0.85, y1, fill=color, outline="")
            self.create_text(left + g_index * group_width + group_width / 2, bottom + 14, text=label, fill=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY)


class StackedBar(tk.Canvas):
    def __init__(self, parent: tk.Misc, height: int = 18, **kwargs) -> None:
        bg = kwargs.pop("bg", StyleManager.BG_CARD)
        super().__init__(parent, height=height, bg=bg, highlightthickness=0, **kwargs)
        self._segments: list[tuple[float, str]] = []
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_data(self, segments: list[tuple[float, str]]) -> None:
        self._segments = segments
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        width, height = max(self.winfo_width(), 10), max(self.winfo_height(), 10)
        total = sum(max(0.0, value) for value, _ in self._segments) or 1.0
        x = 0.0
        for value, color in self._segments:
            w = width * (max(0.0, value) / total)
            self.create_rectangle(x, 0, x + w, height, fill=color, outline="")
            x += w
