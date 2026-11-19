"""Remember the editor's normal bounds and maximized state in Windows screen pixels.

pywebview's size API uses logical pixels. Native WinForms bounds let us include the frame,
respect the taskbar, and restore positions on monitors with different display scaling.
"""
from __future__ import annotations

from ..logs import log

DEFAULT_SIZE = (1200, 760)
MIN_SIZE = (1100, 680)


def _integer(value, default=None):
    try:
        return int(value) if not isinstance(value, bool) else default
    except (TypeError, ValueError, OverflowError):
        return default


def window_geometry(saved: dict, area: tuple[int, int, int, int], scale: float) -> dict:
    """Fit normal bounds to a monitor work area, accepting the old logical-size settings."""
    saved = saved if isinstance(saved, dict) else {}
    left, top, available_w, available_h = area
    minimum_w = min(round(MIN_SIZE[0] * scale), available_w)
    minimum_h = min(round(MIN_SIZE[1] * scale), available_h)
    default_w = min(round(DEFAULT_SIZE[0] * scale), round(available_w * 0.85))
    default_h = min(round(DEFAULT_SIZE[1] * scale), round(available_h * 0.85))
    w, h = _integer(saved.get("w")), _integer(saved.get("h"))
    old_dpi = _integer(saved.get("dpi"))
    if w is not None and h is not None and w > 0 and h > 0:
        factor = 96 * scale / old_dpi if old_dpi and old_dpi > 0 else scale
        w, h = round(w * factor), round(h * factor)
        if old_dpi is None and (w > available_w or h > available_h):
            w, h = default_w, default_h
    else:
        w, h = default_w, default_h
    w = min(available_w, max(minimum_w, w))
    h = min(available_h, max(minimum_h, h))
    x, y = _integer(saved.get("x")), _integer(saved.get("y"))
    if x is None or y is None:
        x, y = left + (available_w - w) // 2, top + (available_h - h) // 2
    x = min(max(x, left), left + available_w - w)
    y = min(max(y, top), top + available_h - h)
    return {"x": x, "y": y, "w": w, "h": h, "dpi": round(96 * scale),
            "maximized": saved.get("maximized") is True}


def restore_placement(window, cfg) -> None:
    """Run on before_show, on the WinForms UI thread, before the first visible frame."""
    from System.Drawing import Point, Rectangle, Size
    from System.Windows.Forms import Cursor, FormStartPosition, FormWindowState, Screen

    native = window.native
    saved = cfg.editor.get("window")
    saved = saved if isinstance(saved, dict) else {}
    x, y = _integer(saved.get("x")), _integer(saved.get("y"))
    if x is not None and y is not None:
        target = Screen.FromRectangle(Rectangle(x, y, max(1, _integer(saved.get("w"), 1)),
                                                max(1, _integer(saved.get("h"), 1))))
    else:
        target = Screen.FromPoint(Cursor.Position)
    area = target.WorkingArea
    native.StartPosition = FormStartPosition.Manual
    # Move to the target monitor first so its DPI governs the size and minimum size.
    native.Location = Point(area.X, area.Y)
    scale = float(native._scale)
    bounds = window_geometry(saved, (area.X, area.Y, area.Width, area.Height), scale)
    native.MinimumSize = Size(min(round(MIN_SIZE[0] * scale), area.Width),
                              min(round(MIN_SIZE[1] * scale), area.Height))
    native.Bounds = Rectangle(bounds["x"], bounds["y"], bounds["w"], bounds["h"])
    last_maximized = bounds["maximized"]

    def track_state(sender, event):
        nonlocal last_maximized
        if native.WindowState != FormWindowState.Minimized:
            last_maximized = native.WindowState == FormWindowState.Maximized

    def remember():
        try:
            normal = native.Bounds if native.WindowState == FormWindowState.Normal else native.RestoreBounds
            cfg.editor = {**cfg.editor, "window": {
                "x": normal.X, "y": normal.Y, "w": normal.Width, "h": normal.Height,
                "dpi": round(float(native._scale) * 96), "maximized": last_maximized,
            }}
            cfg.save()
        except Exception as e:
            log.warning(f"EDITOR could not remember window placement: {e!r}")

    native.Resize += track_state
    window.events.closing += remember
    if last_maximized:
        native.WindowState = FormWindowState.Maximized
