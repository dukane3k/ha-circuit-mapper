"""Unit tests for the step detector (no Home Assistant needed)."""

import importlib.util
import pathlib
import sys

_PATH = (
    pathlib.Path(__file__).parent.parent
    / "custom_components"
    / "circuit_mapper"
    / "detector.py"
)
_spec = importlib.util.spec_from_file_location("cm_detector", _PATH)
detector = importlib.util.module_from_spec(_spec)
sys.modules["cm_detector"] = detector
_spec.loader.exec_module(detector)

StepDetector = detector.StepDetector
KIND_BRANCH = detector.KIND_BRANCH
KIND_UNMONITORED = detector.KIND_UNMONITORED

BRANCH = ["sensor.b1", "sensor.b2", "sensor.b3"]
MAINS = ["sensor.leg_a", "sensor.leg_b"]


def make(**kw):
    d = StepDetector(BRANCH, MAINS, threshold_w=700, settle_s=20, **kw)
    for e in BRANCH:
        d.seed(e, 50, 0)
    for e in MAINS:
        d.seed(e, 500, 0)
    return d


def test_branch_detection_with_leg():
    d = make()
    d.update("sensor.b2", 1550, 15)
    d.update("sensor.leg_a", 2010, 15)
    d.update("sensor.leg_b", 520, 15)
    assert d.finalize(20) == []  # still settling
    [det] = d.finalize(35)
    assert det.kind == KIND_BRANCH
    assert det.channels == ("sensor.b2",)
    assert det.legs == ("sensor.leg_a",)
    assert det.delta_w == 1500
    assert d.active_channels() == ["sensor.b2"]


def test_branch_and_mains_on_different_polls():
    d = make()
    d.update("sensor.leg_b", 2000, 10)
    d.update("sensor.b1", 1500, 25)  # next poll, 15 s later
    [det] = d.finalize(30)
    assert det.channels == ("sensor.b1",)
    assert det.legs == ("sensor.leg_b",)


def test_unmonitored_circuit():
    d = make()
    d.update("sensor.leg_b", 2000, 15)
    for e in BRANCH:
        d.update(e, 60, 15)
    [det] = d.finalize(40)
    assert det.kind == KIND_UNMONITORED
    assert det.channels == ()
    assert det.legs == ("sensor.leg_b",)
    assert det.delta_w == 1500


def test_240v_load_shows_both_legs():
    d = make()
    d.update("sensor.b3", 3050, 15)
    d.update("sensor.leg_a", 2000, 15)
    d.update("sensor.leg_b", 2000, 15)
    [det] = d.finalize(40)
    assert det.legs == ("sensor.leg_a", "sensor.leg_b")


def test_load_left_on_counts_once_then_retriggers_after_off():
    d = make()
    d.update("sensor.b1", 1550, 15)
    d.update("sensor.b1", 1560, 30)
    d.update("sensor.b1", 1540, 45)
    assert len(d.finalize(60)) == 1
    d.update("sensor.b1", 60, 60)  # off
    assert d.active_channels() == []
    d.update("sensor.b1", 1550, 75)  # on again
    assert len(d.finalize(100)) == 1


def test_ramp_over_two_polls_reports_peak():
    d = make()
    d.update("sensor.b1", 800, 15)  # low setting / ramping
    d.update("sensor.b1", 1550, 30)
    [det] = d.finalize(40)
    assert det.delta_w == 1500


def test_noise_below_threshold_ignored():
    d = make()
    for t, w in [(15, 300), (30, 120), (45, 600), (60, 80)]:
        d.update("sensor.b1", w, t)
    assert d.finalize(200) == []


def test_existing_load_baseline():
    """A dryer plugged into an already-busy circuit is still found."""
    d = make()
    d.update("sensor.b2", 900, 15)  # another load comes on first
    # 850 W rise is above threshold, so that is itself a detection
    assert len(d.finalize(40)) == 1
    # Now it stays at 900 W; add the hair dryer on top.
    d.update("sensor.b2", 900, 45)
    d.update("sensor.b2", 900, 60)
    d.update("sensor.b2", 60, 75)  # the other thing turns off
    d.update("sensor.b2", 1600, 150)
    [det] = d.finalize(200)
    assert det.delta_w == 1540


def test_old_samples_expire_from_baseline():
    d = make(baseline_s=60)
    d.update("sensor.b1", 1550, 15)
    d.finalize(40)
    # Load stays on for a long time; then off; baseline reflects recent values.
    for t in range(30, 300, 15):
        d.update("sensor.b1", 1550, t)
    d.update("sensor.b1", 60, 300)
    assert d.active_channels() == []


def test_two_branch_channels_grouped():
    """Two clamps on a double-pole breaker rise together."""
    d = make()
    d.update("sensor.b3", 1550, 15)
    d.update("sensor.b1", 1550, 15)
    [det] = d.finalize(40)
    assert det.channels == ("sensor.b1", "sensor.b3")  # config order
    assert det.delta_w == 3000


def test_separate_events_not_grouped():
    d = make()
    d.update("sensor.b1", 1550, 15)
    d.update("sensor.b1", 50, 45)
    d.update("sensor.b2", 1550, 90)
    dets = d.finalize(200)
    assert [x.channels for x in dets] == [("sensor.b1",), ("sensor.b2",)]


def test_threshold_change_and_validation():
    d = make()
    d.threshold_w = 2000
    d.update("sensor.b1", 1550, 15)
    assert d.finalize(60) == []
    try:
        d.threshold_w = 0
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_duplicate_entity_rejected():
    try:
        StepDetector(["sensor.x"], ["sensor.x"])
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_unknown_entity_ignored_and_reset():
    d = make()
    d.update("sensor.nope", 5000, 15)
    d.update("sensor.b1", 1550, 15)
    d.reset()
    assert d.finalize(100) == []
    assert d.active_channels() == []


def test_logged_channels():
    d = make()
    d.update("sensor.b1", 1550, 15)
    assert d.logged_channels() == []
    d.finalize(40)
    assert d.logged_channels() == ["sensor.b1"]
    d.update("sensor.b1", 50, 45)
    assert d.logged_channels() == []
