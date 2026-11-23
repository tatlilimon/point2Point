"""Measurement maths and monitor parsing for Point2Point.

Pure functions with no Tk or subprocess calls, so they can be unit-tested.
"""

import math
import re

# Unit keys in display order.
UNITS = ["px", "pt", "em", "rem", "%", "vw", "vh", "vmin", "vmax",
         "cm", "mm", "in", "pc", "Q", "ch", "ex"]

DEFAULT_DPI = 96.0
DEFAULT_FONT_PX = 16.0

_DECIMALS = {"px": 2, "pt": 2}  # everything else: 4


class SettingsError(ValueError):
    """A DPI or font size that cannot be used for conversions."""


def parse_positive(text, name):
    """Parse a settings field; it must be a finite number greater than 0."""
    try:
        value = float(str(text).strip().replace(",", "."))
    except ValueError:
        raise SettingsError(f"{name} must be a number") from None
    if not math.isfinite(value) or value <= 0:
        raise SettingsError(f"{name} must be greater than 0")
    return value


def distance(p1, p2):
    """Euclidean distance in pixels between two (x, y) points."""
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


def convert(distance_px, dpi=DEFAULT_DPI, font_px=DEFAULT_FONT_PX, viewport_w=1920, viewport_h=1080):
    """Convert a pixel distance into every unit.

    Physical units (in, cm, mm, Q, pt, pc) use *dpi*: 1in = dpi px, 1pt = 1/72in,
    1pc = 12pt. At 96 DPI they equal CSS's reference units (1in = 96px, 1px = 0.75pt).
    em and rem use *font_px*; ch and ex are approximated as 0.5em.
    vw, vh, vmin, vmax and % are relative to the measured monitor (the viewport).
    """
    inches = distance_px / dpi
    points = inches * 72
    vmin = min(viewport_w, viewport_h)
    vmax = max(viewport_w, viewport_h)
    return {
        "px": distance_px,
        "pt": points,
        "pc": points / 12,
        "in": inches,
        "cm": inches * 2.54,
        "mm": inches * 25.4,
        "Q": inches * 25.4 * 4,
        "em": distance_px / font_px,
        "rem": distance_px / font_px,
        "ch": distance_px / (font_px * 0.5),
        "ex": distance_px / (font_px * 0.5),
        "vw": distance_px / viewport_w * 100,
        "vh": distance_px / viewport_h * 100,
        "%": distance_px / viewport_w * 100,
        "vmin": distance_px / vmin * 100,
        "vmax": distance_px / vmax * 100,
    }


def format_values(values):
    """Format converted values for display, e.g. {"px": "100.00 px", "in": "1.0417 in"}."""
    return {unit: f"{value:.{_DECIMALS.get(unit, 4)}f} {unit}" for unit, value in values.items()}


# --- monitors -----------------------------------------------------------------

_XRANDR_LINE = re.compile(r"^(\S+)\s+connected\s+(?:primary\s+)?(\d+)x(\d+)\+(\d+)\+(\d+)")


def parse_xrandr(output):
    """Monitors from ``xrandr --query``; connected but disabled outputs are skipped."""
    monitors = []
    for line in output.splitlines():
        match = _XRANDR_LINE.match(line)
        if match:
            name, w, h, x, y = match.groups()
            monitors.append({"name": name, "width": int(w), "height": int(h), "x": int(x), "y": int(y)})
    return sorted(monitors, key=lambda m: (m["x"], m["y"]))


def parse_wlr_randr(output):
    """Monitors from ``wlr-randr``.

    Each output is a block: a header line, then indented properties. The
    position line comes after the mode list, so a block is only complete when
    the next header (or the end) is reached. Disabled outputs are skipped.
    """
    monitors = []
    block = None

    def finish(current):
        if current and current.get("enabled", True) and "width" in current:
            monitors.append({key: current[key] for key in ("name", "width", "height", "x", "y")})

    for line in output.splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():
            finish(block)
            block = {"name": line.split()[0], "x": 0, "y": 0}
            continue
        if block is None:
            continue
        text = line.strip()
        if text.lower().startswith("enabled:"):
            block["enabled"] = text.split(":", 1)[1].strip().lower() == "yes"
        position = re.match(r"Position:\s*(-?\d+),\s*(-?\d+)", text)
        if position:
            block["x"], block["y"] = int(position.group(1)), int(position.group(2))
        mode = re.match(r"(\d+)x(\d+)\s+px.*\bcurrent\b", text)
        if mode:
            block["width"], block["height"] = int(mode.group(1)), int(mode.group(2))
    finish(block)
    return sorted(monitors, key=lambda m: (m["x"], m["y"]))


def desktop_bounds(monitors):
    """Size of the area covering every monitor: (width, height)."""
    if not monitors:
        return None
    width = max(m["x"] + m["width"] for m in monitors) - min(m["x"] for m in monitors)
    height = max(m["y"] + m["height"] for m in monitors) - min(m["y"] for m in monitors)
    return width, height


def viewport_size(selection, monitors, fallback):
    """(width, height) used for vw, vh and %: the selected monitor, or the whole
    desktop when *selection* is "all" (or invalid). *fallback* is Tk's screen size."""
    if isinstance(selection, int) and 0 <= selection < len(monitors):
        return monitors[selection]["width"], monitors[selection]["height"]
    return desktop_bounds(monitors) or fallback


def crop_box(monitor, image_size):
    """Crop rectangle (x1, y1, x2, y2) for *monitor*, clamped to the screenshot size."""
    full_w, full_h = image_size
    x1 = max(0, min(monitor["x"], full_w))
    y1 = max(0, min(monitor["y"], full_h))
    x2 = max(0, min(monitor["x"] + monitor["width"], full_w))
    y2 = max(0, min(monitor["y"] + monitor["height"], full_h))
    return x1, y1, x2, y2


NO_SCREENSHOT_TOOL = (
    "No screenshot tool worked. Install one: gnome-screenshot (GNOME), grim (Sway, Hyprland, "
    "other wlroots compositors) or scrot (X11). macOS uses the built-in screencapture."
)
