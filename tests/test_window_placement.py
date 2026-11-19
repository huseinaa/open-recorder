"""Window placement stays usable across old settings, monitor changes and display scaling."""
import pytest

from open_recorder.editor.placement import window_geometry


def test_first_launch_is_centered_and_fits_work_area():
    bounds = window_geometry({}, (0, 0, 1920, 1020), 1.25)
    assert bounds == {"x": 210, "y": 76, "w": 1500, "h": 867, "dpi": 120, "maximized": False}


def test_saved_normal_bounds_and_maximized_state_are_restored():
    saved = {"x": 230, "y": 90, "w": 1450, "h": 880, "dpi": 120, "maximized": True}
    assert window_geometry(saved, (0, 0, 1920, 1020), 1.25) == saved


def test_oversized_legacy_settings_recover_to_centered_default():
    bounds = window_geometry({"w": 1440, "h": 900}, (0, 0, 1920, 1020), 1.25)
    assert bounds == window_geometry({}, (0, 0, 1920, 1020), 1.25)


def test_valid_legacy_sizes_remain_compatible():
    bounds = window_geometry({"w": 1120, "h": 700}, (0, 0, 1920, 1020), 1.25)
    assert bounds["w"] == 1400 and bounds["h"] == 875
    assert bounds["x"] == 260 and bounds["y"] == 72


def test_disconnected_monitor_and_oversized_window_are_clamped():
    saved = {"x": 3000, "y": -1000, "w": 3000, "h": 2000, "dpi": 96}
    bounds = window_geometry(saved, (0, 0, 1366, 728), 1)
    assert (bounds["x"], bounds["y"], bounds["w"], bounds["h"]) == (0, 0, 1366, 728)


def test_monitor_left_of_primary_preserves_negative_position():
    saved = {"x": -1800, "y": 40, "w": 1200, "h": 760, "dpi": 96}
    bounds = window_geometry(saved, (-1920, 0, 1920, 1040), 1)
    assert bounds["x"] == -1800 and bounds["y"] == 40


def test_display_scale_change_preserves_logical_size():
    saved = {"x": 100, "y": 40, "w": 1200, "h": 760, "dpi": 96}
    bounds = window_geometry(saved, (0, 0, 2560, 1400), 1.5)
    assert bounds["w"] == 1800 and bounds["h"] == 1140


def test_small_work_area_limits_minimum_window_size():
    bounds = window_geometry({}, (0, 40, 1280, 700), 1.5)
    assert (bounds["x"], bounds["y"], bounds["w"], bounds["h"]) == (0, 40, 1280, 700)


@pytest.mark.parametrize("saved", [None, [], {"w": "bad", "h": None},
                                    {"x": float("inf"), "y": "bad", "w": -1, "h": 0}])
def test_invalid_settings_use_visible_defaults(saved):
    assert window_geometry(saved, (0, 0, 1920, 1020), 1.25) == window_geometry({}, (0, 0, 1920, 1020), 1.25)
