import math
import os
import stat

import pytest

import measure_core as mc


def approx(value):
    return pytest.approx(value, rel=1e-9, abs=1e-9)


# --- settings ---------------------------------------------------------------------

@pytest.mark.parametrize("text, value", [("96", 96.0), (" 144 ", 144.0), ("96,5", 96.5), ("0.5", 0.5)])
def test_valid_settings(text, value):
    assert mc.parse_positive(text, "DPI") == value


@pytest.mark.parametrize("text", ["", "abc", "0", "-96", "inf", "nan"])
def test_invalid_settings(text):
    with pytest.raises(mc.SettingsError):
        mc.parse_positive(text, "DPI")


# --- conversions --------------------------------------------------------------------

def test_distance():
    assert mc.distance((0, 0), (3, 4)) == 5
    assert mc.distance((10, 10), (10, 10)) == 0


def test_css_reference_units_at_96_dpi():
    v = mc.convert(96, dpi=96, font_px=16, viewport_w=1920, viewport_h=1080)
    assert v["px"] == 96
    assert v["in"] == approx(1)
    assert v["pt"] == approx(72)  # 1px = 0.75pt
    assert v["pc"] == approx(6)
    assert v["cm"] == approx(2.54)
    assert v["mm"] == approx(25.4)
    assert v["Q"] == approx(101.6)
    assert v["em"] == approx(6) and v["rem"] == approx(6)
    assert v["ch"] == approx(12) and v["ex"] == approx(12)
    assert v["vw"] == approx(5) and v["%"] == approx(5)
    assert v["vh"] == approx(96 / 1080 * 100)
    assert v["vmin"] == approx(v["vh"]) and v["vmax"] == approx(v["vw"])


def test_points_follow_the_dpi_setting():
    # The old code used px * 0.75 for pt regardless of DPI, so at 144 DPI one inch
    # (144 px) came out as 108 pt instead of 72.
    v = mc.convert(144, dpi=144)
    assert v["in"] == approx(1)
    assert v["pt"] == approx(72)
    assert v["pc"] == approx(6)


def test_portrait_viewport():
    v = mc.convert(108, viewport_w=1080, viewport_h=1920)
    assert v["vmin"] == approx(10)
    assert v["vmax"] == approx(108 / 1920 * 100)


def test_every_unit_is_converted_and_formatted():
    values = mc.convert(100)
    assert set(values) == set(mc.UNITS)
    text = mc.format_values(values)
    assert text["px"] == "100.00 px"
    assert text["pt"] == "75.00 pt"
    assert text["in"] == "1.0417 in"
    assert all(math.isfinite(v) for v in values.values())


# --- monitors -----------------------------------------------------------------------

XRANDR = """Screen 0: minimum 320 x 200, current 3840 x 1680, maximum 16384 x 16384
DP-3 connected 1920x1080+1920+600 (normal left inverted right x axis y axis) 527mm x 296mm
   1920x1080     60.00*+
eDP-1 connected primary 1920x1080+0+0 (normal left inverted right x axis y axis) 344mm x 194mm
   1920x1080     60.02*+
HDMI-1 connected (normal left inverted right x axis y axis)
DP-1 disconnected (normal left inverted right x axis y axis)
"""


def test_parse_xrandr():
    monitors = mc.parse_xrandr(XRANDR)
    assert [m["name"] for m in monitors] == ["eDP-1", "DP-3"]  # left to right, HDMI-1 has no mode
    assert monitors[1] == {"name": "DP-3", "width": 1920, "height": 1080, "x": 1920, "y": 600}


WLR_RANDR = """DP-1 "Dell Inc. DELL U2415 ABC (DP-1)"
  Make: Dell Inc.
  Enabled: yes
  Modes:
    1920x1200 px, 59.950001 Hz (preferred, current)
    1600x1200 px, 60.000000 Hz
  Position: 2560,0
  Transform: normal
  Scale: 1.000000
eDP-1 "Built-in"
  Enabled: yes
  Modes:
    2560x1600 px, 60.001999 Hz (preferred, current)
  Position: 0,0
  Scale: 1.000000
HDMI-A-1 "Projector"
  Enabled: no
  Modes:
    1280x720 px, 60.000000 Hz (preferred)
  Position: 0,0
"""


def test_parse_wlr_randr_reads_the_position_after_the_modes():
    # Position comes after the mode list; the old parser emitted every monitor at (0, 0).
    monitors = mc.parse_wlr_randr(WLR_RANDR)
    assert monitors == [
        {"name": "eDP-1", "width": 2560, "height": 1600, "x": 0, "y": 0},
        {"name": "DP-1", "width": 1920, "height": 1200, "x": 2560, "y": 0},
    ]


def test_viewport_follows_the_selection():
    monitors = mc.parse_xrandr(XRANDR)
    assert mc.viewport_size(1, monitors, (800, 600)) == (1920, 1080)
    # "All monitors" uses the whole desktop; the old code kept the last monitor's size.
    assert mc.viewport_size("all", monitors, (800, 600)) == (3840, 1680)
    assert mc.viewport_size(5, monitors, (800, 600)) == (3840, 1680)
    assert mc.viewport_size("all", [], (800, 600)) == (800, 600)


def test_desktop_bounds_and_crop_box():
    monitors = mc.parse_xrandr(XRANDR)
    assert mc.desktop_bounds(monitors) == (3840, 1680)
    assert mc.desktop_bounds([]) is None
    assert mc.crop_box(monitors[1], (3840, 1680)) == (1920, 600, 3840, 1680)
    # A screenshot smaller than the reported layout is clamped, not over-read.
    assert mc.crop_box(monitors[1], (2000, 1000)) == (1920, 600, 2000, 1000)


# --- screenshot handling (no display needed: the window is never created) -----------

def test_missing_screenshot_tools_are_reported_and_temp_dir_removed(monkeypatch):
    import pixel_measure

    seen_modes = []

    def no_tool(command, **kwargs):
        target = command[-1]
        seen_modes.append(stat.S_IMODE(os.stat(os.path.dirname(target)).st_mode))
        raise FileNotFoundError(command[0])

    monkeypatch.setattr(pixel_measure.subprocess, "run", no_tool)
    monkeypatch.setattr(pixel_measure, "HAS_PIL", False)
    results = []
    overlay = pixel_measure.ScreenshotMeasure(None, lambda *args: results.append(args))

    assert results == [(None, None, mc.NO_SCREENSHOT_TOOL)]
    assert seen_modes and all(mode == 0o700 for mode in seen_modes)  # private directory
    assert not os.path.exists(overlay.screenshot_dir)
    assert not overlay.screenshot_path.startswith("/tmp/pixel_measure")
