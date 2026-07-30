"""Clipboard helpers for Entry/Text widgets (incl. RU keyboard layouts)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

_CLIPBOARD_SEQUENCES = (
    "<Control-v>",
    "<Control-V>",
    "<Control-Insert>",
    "<Shift-Insert>",
    "<Control-c>",
    "<Control-C>",
    "<Control-x>",
    "<Control-X>",
    "<Control-a>",
    "<Control-A>",
    "<Control-KeyPress>",
    "<Button-3>",
)


def control_action(event: tk.Event) -> str | None:
    """Map Ctrl shortcuts even with RU keyboard layout (by keycode / Cyrillic keysym)."""
    keycode = int(getattr(event, "keycode", 0) or 0)
    keysym = str(getattr(event, "keysym", "") or "").lower()
    # Physical keys on Windows: A=65 C=67 V=86 X=88
    if keycode == 67 or keysym in {"c", "с"}:
        return "copy"
    if keycode == 86 or keysym in {"v", "м"}:
        return "paste"
    if keycode == 88 or keysym in {"x", "ч"}:
        return "cut"
    if keycode == 65 or keysym in {"a", "ф"}:
        return "select_all"
    return None


def _read_clipboard(widget: tk.Misc) -> str:
    owners: list[tk.Misc] = [widget.winfo_toplevel(), widget]
    for owner in owners:
        try:
            owner.update_idletasks()
            value = owner.clipboard_get()
            if value:
                return value
        except tk.TclError:
            continue
    return ""


def _write_clipboard(text: str, widget: tk.Misc) -> None:
    if text is None:
        return
    value = str(text)
    for owner in (widget.winfo_toplevel(), widget):
        try:
            owner.clipboard_clear()
            owner.clipboard_append(value)
            owner.update_idletasks()
            return
        except tk.TclError:
            continue


def _clear_clipboard_binds(widget: tk.Misc) -> None:
    for seq in _CLIPBOARD_SEQUENCES:
        try:
            widget.unbind(seq)
        except tk.TclError:
            pass
    if hasattr(widget, "_clipboard_bound"):
        delattr(widget, "_clipboard_bound")


def bind_entry(entry: tk.Entry | ttk.Entry, *, readonly: bool = False) -> None:
    _clear_clipboard_binds(entry)

    def paste(_event: tk.Event | None = None) -> str:
        if readonly:
            return "break"
        text = _read_clipboard(entry)
        if not text:
            return "break"
        try:
            if entry.selection_present():
                entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            pass
        try:
            state = str(entry.cget("state"))
            if state == "readonly":
                entry.configure(state="normal")
                entry.insert(tk.INSERT, text)
                entry.configure(state="readonly")
            else:
                entry.insert(tk.INSERT, text)
        except tk.TclError:
            pass
        return "break"

    def copy(_event: tk.Event | None = None) -> str:
        try:
            if entry.selection_present():
                text = entry.selection_get()
            else:
                text = entry.get()
            _write_clipboard(text, entry)
        except tk.TclError:
            pass
        return "break"

    def cut(_event: tk.Event | None = None) -> str:
        if readonly:
            return "break"
        try:
            state = str(entry.cget("state"))
            if entry.selection_present():
                text = entry.selection_get()
                _write_clipboard(text, entry)
                if state == "readonly":
                    entry.configure(state="normal")
                    entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
                    entry.configure(state="readonly")
                else:
                    entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
            else:
                text = entry.get()
                _write_clipboard(text, entry)
                if state == "readonly":
                    entry.configure(state="normal")
                    entry.delete(0, tk.END)
                    entry.configure(state="readonly")
                else:
                    entry.delete(0, tk.END)
        except tk.TclError:
            pass
        return "break"

    def select_all(_event: tk.Event | None = None) -> str:
        entry.select_range(0, tk.END)
        entry.icursor(tk.END)
        return "break"

    def handle_control(event: tk.Event) -> str | None:
        action = control_action(event)
        if action == "paste" and not readonly:
            return paste(event)
        if action == "select_all":
            return select_all(event)
        if action == "copy":
            return copy(event)
        if action == "cut" and not readonly:
            return cut(event)
        return None

    for seq, handler in (
        ("<Control-v>", paste),
        ("<Control-V>", paste),
        ("<Control-Insert>", paste),
        ("<Shift-Insert>", paste),
        ("<Control-c>", copy),
        ("<Control-C>", copy),
        ("<Control-x>", cut),
        ("<Control-X>", cut),
        ("<Control-a>", select_all),
        ("<Control-A>", select_all),
        ("<Control-KeyPress>", handle_control),
    ):
        entry.bind(seq, handler)

    menu = tk.Menu(entry, tearoff=False)
    if not readonly:
        menu.add_command(label="Вырезать", command=lambda: cut())
        menu.add_command(label="Копировать", command=lambda: copy())
        menu.add_command(label="Вставить", command=lambda: paste())
        menu.add_separator()
    else:
        menu.add_command(label="Копировать", command=lambda: copy())
        menu.add_separator()
    menu.add_command(label="Выделить все", command=lambda: select_all())

    def show_menu(event: tk.Event) -> str:
        entry.focus_set()
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    entry.bind("<Button-3>", show_menu)
    entry._clipboard_bound = True  # type: ignore[attr-defined]


def bind_text(text_widget: tk.Text, *, readonly: bool = False) -> None:
    _clear_clipboard_binds(text_widget)

    def paste(_event: tk.Event | None = None) -> str:
        if readonly:
            return "break"
        text = _read_clipboard(text_widget)
        if not text:
            return "break"
        try:
            text_widget.delete(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            pass
        text_widget.insert(tk.INSERT, text)
        return "break"

    def copy(_event: tk.Event | None = None) -> str:
        try:
            if text_widget.tag_ranges(tk.SEL):
                text = text_widget.get(tk.SEL_FIRST, tk.SEL_LAST)
            else:
                text = text_widget.get("1.0", "end-1c")
            _write_clipboard(text, text_widget)
        except tk.TclError:
            pass
        return "break"

    def cut(_event: tk.Event | None = None) -> str:
        if readonly:
            return "break"
        try:
            if text_widget.tag_ranges(tk.SEL):
                text = text_widget.get(tk.SEL_FIRST, tk.SEL_LAST)
                _write_clipboard(text, text_widget)
                text_widget.delete(tk.SEL_FIRST, tk.SEL_LAST)
            else:
                text = text_widget.get("1.0", "end-1c")
                _write_clipboard(text, text_widget)
                text_widget.delete("1.0", tk.END)
        except tk.TclError:
            pass
        return "break"

    def select_all(_event: tk.Event | None = None) -> str:
        text_widget.tag_add(tk.SEL, "1.0", "end-1c")
        text_widget.mark_set(tk.INSERT, "1.0")
        text_widget.see(tk.INSERT)
        return "break"

    def handle_control(event: tk.Event) -> str | None:
        action = control_action(event)
        if action == "paste" and not readonly:
            return paste(event)
        if action == "select_all":
            return select_all(event)
        if action == "copy":
            return copy(event)
        if action == "cut" and not readonly:
            return cut(event)
        return None

    for seq, handler in (
        ("<Control-v>", paste),
        ("<Control-V>", paste),
        ("<Control-Insert>", paste),
        ("<Shift-Insert>", paste),
        ("<Control-c>", copy),
        ("<Control-C>", copy),
        ("<Control-x>", cut),
        ("<Control-X>", cut),
        ("<Control-a>", select_all),
        ("<Control-A>", select_all),
        ("<Control-KeyPress>", handle_control),
    ):
        text_widget.bind(seq, handler)

    menu = tk.Menu(text_widget, tearoff=False)
    if not readonly:
        menu.add_command(label="Вырезать", command=lambda: cut())
        menu.add_command(label="Копировать", command=lambda: copy())
        menu.add_command(label="Вставить", command=lambda: paste())
        menu.add_separator()
    else:
        menu.add_command(label="Копировать", command=lambda: copy())
        menu.add_separator()
    menu.add_command(label="Выделить все", command=lambda: select_all())

    def show_menu(event: tk.Event) -> str:
        text_widget.focus_set()
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    text_widget.bind("<Button-3>", show_menu)
    text_widget._clipboard_bound = True  # type: ignore[attr-defined]


def bind_widget_tree(root: tk.Misc) -> None:
    """Recursively enable copy/paste on all Entry and Text descendants."""
    stack: list[tk.Misc] = [root]
    while stack:
        widget = stack.pop()
        try:
            children = widget.winfo_children()
        except tk.TclError:
            continue
        stack.extend(children)
        try:
            cls = widget.winfo_class()
        except tk.TclError:
            continue
        if cls in {"Entry", "TEntry"}:
            try:
                state = str(widget.cget("state"))
            except tk.TclError:
                state = "normal"
            # Paste allowed on normal/readonly; disabled stays copy-only.
            bind_entry(widget, readonly=state == "disabled")  # type: ignore[arg-type]
        elif cls == "Text":
            try:
                state = str(widget.cget("state"))
            except tk.TclError:
                state = "normal"
            bind_text(widget, readonly=state in {"disabled"})  # type: ignore[arg-type]
