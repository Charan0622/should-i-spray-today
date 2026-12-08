"""Unit tests for the deterministic rule engine (no LLM, no network)."""
from datetime import datetime, timedelta

import pytest

from sprayva import products, rules

REG = {
    "general_defaults": {
        "wind_min_mph": {"value": 3, "source": "ext#wind"},
        "wind_max_mph": {"value": 10, "source": "ext#wind"},
        "gust_max_mph": {"value": 15, "source": "ext#wind"},
        "temp_max_f": {"value": 90, "source": "ext#heat"},
        "temp_min_f": {"value": 40, "source": "ext#heat"},
        "rh_min_pct": {"value": 40, "source": "ext#heat"},
        "rain_free_hours": {"value": 2, "source": "ext#rain"},
        "rain_prob_threshold_pct": {"value": 40, "source": "ext#rain"},
    },
    "products": {
        "herb": {"name": "Test Herbicide", "aliases": ["herbx"], "bee_toxic": False,
                 "thresholds": {"wind_max_mph": {"value": 10, "source": "label_herb#wind"},
                                "rain_free_hours": {"value": 4, "source": "label_herb#rain"},
                                "temp_max_f": {"value": 85, "source": "label_herb#temp"}}},
        "bug": {"name": "Test Insecticide", "aliases": ["bugx"], "bee_toxic": True, "thresholds": {}},
    },
}


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(products, "load_registry", lambda: REG)


def make_fc(n=48, **over):
    start = datetime(2026, 7, 15, 0)
    rows = []
    for i in range(n):
        t = (start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M")
        r = {"time": t, "temp_f": 70, "rh_pct": 60, "precip_prob_pct": 0, "precip_in": 0.0,
             "wind_mph": 5, "gust_mph": 9, "wind_dir_deg": 270}
        r.update(over.get(t, {}))
        rows.append(r)
    return {"now": "2026-07-15T06:00", "location": {"name": "Test"}, "source": "test", "issued": "x", "hourly": rows}


def test_good_conditions_safe():
    assert rules.check_window(make_fc(), "2026-07-15T07:00", 2, "herb")["status"] == "SAFE"


def test_high_wind_wait():
    fc = make_fc(**{"2026-07-15T08:00": {"wind_mph": 18, "gust_mph": 28}})
    res = rules.check_window(fc, "2026-07-15T07:00", 2, "herb")
    assert res["status"] == "WAIT"
    assert any("wind 18" in r for r in res["reasons"])


def test_gusts_alone_wait():
    fc = make_fc(**{"2026-07-15T07:00": {"gust_mph": 20}})
    assert rules.check_window(fc, "2026-07-15T07:00", 1, "herb")["status"] == "WAIT"


def test_rain_within_label_rain_free_period_wait():
    # application 07-09, label needs 4 rain-free hours -> rain at 11:00 violates
    fc = make_fc(**{"2026-07-15T11:00": {"precip_prob_pct": 70, "precip_in": 0.05}})
    res = rules.check_window(fc, "2026-07-15T07:00", 2, "herb")
    assert res["status"] == "WAIT"
    # the general default (2 h) would not have caught it with an unknown product -> still not SAFE
    assert rules.check_window(fc, "2026-07-15T07:00", 2, "unknown")["status"] == "INSUFFICIENT_INFO"


def test_low_rain_chance_is_caution():
    fc = make_fc(**{"2026-07-15T10:00": {"precip_prob_pct": 20}})
    assert rules.check_window(fc, "2026-07-15T07:00", 2, "herb")["status"] == "CAUTION"


def test_label_temperature_limit_is_wait_general_is_caution():
    fc = make_fc(**{"2026-07-15T14:00": {"temp_f": 88}})
    assert rules.check_window(fc, "2026-07-15T14:00", 1, "herb")["status"] == "WAIT"  # label 85F
    fc2 = make_fc(**{"2026-07-15T14:00": {"temp_f": 95}})
    assert rules.check_window(fc2, "2026-07-15T14:00", 1, "bug")["status"] in ("CAUTION", "WAIT")


def test_low_wind_inversion_caution():
    fc = make_fc(**{"2026-07-15T07:00": {"wind_mph": 1}})
    res = rules.check_window(fc, "2026-07-15T07:00", 1, "herb")
    assert res["status"] == "CAUTION" and any("inversion" in r for r in res["reasons"])


def test_missing_humidity_is_caution_not_safe():
    fc = make_fc()
    for r in fc["hourly"]:
        r["rh_pct"] = None
    res = rules.check_window(fc, "2026-07-15T07:00", 2, "herb")
    assert res["status"] == "CAUTION" and "humidity" in res["missing"]


def test_missing_wind_insufficient():
    fc = make_fc(**{"2026-07-15T07:00": {"wind_mph": None}})
    assert rules.check_window(fc, "2026-07-15T07:00", 1, "herb")["status"] == "INSUFFICIENT_INFO"


def test_unknown_product_never_safe_but_can_wait():
    assert rules.check_window(make_fc(), "2026-07-15T07:00", 2, None)["status"] == "INSUFFICIENT_INFO"
    fc = make_fc(**{"2026-07-15T07:00": {"wind_mph": 20}})
    assert rules.check_window(fc, "2026-07-15T07:00", 1, None)["status"] == "WAIT"


def test_bee_toxic_daytime():
    assert rules.check_window(make_fc(), "2026-07-15T10:00", 1, "bugx")["status"] == "CAUTION"
    assert rules.check_window(make_fc(), "2026-07-15T10:00", 1, "bugx", near_pollinators=True)["status"] == "WAIT"
    assert rules.check_window(make_fc(), "2026-07-15T20:00", 1, "bugx")["status"] == "SAFE"


def test_past_and_beyond_horizon():
    assert rules.check_window(make_fc(), "2026-07-15T02:00", 1, "herb")["status"] == "INSUFFICIENT_INFO"
    assert rules.check_window(make_fc(n=10), "2026-07-15T08:00", 2, "herb")["status"] == "INSUFFICIENT_INFO"


def test_find_window_skips_bad_hours():
    over = {f"2026-07-15T{h:02d}:00": {"wind_mph": 18} for h in range(6, 12)}
    res = rules.find_window(make_fc(**over), "herb", duration_hours=2, horizon_hours=24)
    assert res["status"] == "SAFE"
    assert res["best_window"]["start"] == "2026-07-15T12:00"


def test_find_window_none_available():
    over = {(datetime(2026, 7, 15) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M"): {"wind_mph": 25}
            for h in range(48)}
    assert rules.find_window(make_fc(**over), "herb", horizon_hours=24)["status"] == "WAIT"
