"""Render the actual Home Assistant controller Jinja under representative room conditions.

This test is read-only. It does not connect to HA or command physical purifiers.
"""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import yaml
from jinja2.nativetypes import NativeEnvironment

ROOT = Path(__file__).resolve().parents[1]
AUTOMATION = yaml.safe_load((ROOT / "config/automations.yaml").read_text())[0]
NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)


class DeviceState:
    def __init__(self, value, updated=NOW, changed=None):
        self.state = str(value)
        self.last_reported = updated
        self.last_changed = changed or updated


class States:
    def __init__(self, mapping):
        self.mapping = mapping

    def __call__(self, entity_id):
        return self.mapping.get(entity_id, DeviceState("unknown")).state

    def __getitem__(self, entity_id):
        return self.mapping[entity_id]

    def __getattr__(self, domain):
        return SimpleNamespace(**{
            entity.split(".", 1)[1]: state
            for entity, state in self.mapping.items() if entity.startswith(domain + ".")
        })


def is_number(value):
    try:
        return float(value) == float(value) and abs(float(value)) != float("inf")
    except (ValueError, TypeError):
        return False


def simulate(indoor=65, outdoor=120, running=False, since_on=900, current=3,
             level_age=900, trend=0, trend_coverage=1.0, hour=14,
             enabled=True, room=0, old_indoor=False, old_outdoor=False, mode="Manual",
             smoothed=None, smooth_coverage=1.0):
    room_cfg = AUTOMATION["actions"][0]["variables"]["rooms"][room]
    time = NOW.replace(hour=hour)
    mapping = {
        room_cfg["purifier"]: DeviceState("on" if running else "off", time, time - timedelta(seconds=since_on)),
        room_cfg["level"]: DeviceState(str(current), time, time - timedelta(seconds=level_age)),
        room_cfg["mode"]: DeviceState(mode),
        room_cfg["enabled"]: DeviceState("on" if enabled else "off"),
        room_cfg["indoor"]: DeviceState(indoor, time - timedelta(hours=2) if old_indoor else time),
        room_cfg["trend"]: DeviceState(trend),
        room_cfg["smooth"]: DeviceState("unavailable" if smoothed is None else smoothed, time),
        "sensor.airly_outdoor_pm_pct": DeviceState(
            "unavailable" if outdoor is None else outdoor,
            time - timedelta(hours=2) if old_outdoor else time,
        ),
    }
    states = States(mapping)
    env = NativeEnvironment()
    env.globals.update({
        "states": states,
        "is_number": is_number,
        "is_state": lambda entity, v: states(entity) == v,
        "state_attr": lambda entity, name: (
            (smooth_coverage if entity == room_cfg["smooth"] else trend_coverage)
            if name == "age_coverage_ratio" else None),
        "now": lambda: time,
        "as_timestamp": lambda value, default=0: value.timestamp() if hasattr(value, "timestamp") else default,
    })
    ctx = {"repeat": SimpleNamespace(item=room_cfg)}
    def render(expr):
        return env.from_string(expr).render(**ctx) if isinstance(expr, str) else expr
    for k, expr in AUTOMATION["actions"][0]["variables"].items():
        ctx[k] = render(expr)
    sequence = AUTOMATION["actions"][1]["repeat"]["sequence"]
    first_guard = sequence[0]["if"][0]["value_template"]
    if not render(first_guard):
        return {"enabled": False, "calls": []}
    for step in sequence[0]["then"]:
        if "variables" in step:
            for k, expr in step["variables"].items():
                ctx[k] = render(expr)
    calls = []
    for step in sequence[0]["then"]:
        if "if" in step and "then" in step and render(step["if"][0]["value_template"]):
            calls.extend(action["action"] for action in step["then"] if "action" in action)
    return {**ctx, "enabled": True, "calls": calls}


class RoomControllerTests(unittest.TestCase):
    def test_indoor_100_without_outdoor_starts(self):
        s = simulate(indoor=100, outdoor=None)
        self.assertTrue(s["want_on"])
        self.assertIn("switch.turn_on", s["calls"])

    def test_start_12_equivalent_is_independent_of_airly(self):
        self.assertFalse(simulate(indoor=79.9, outdoor=150)["want_on"])
        self.assertTrue(simulate(indoor=80, outdoor=None)["want_on"])
        self.assertTrue(simulate(indoor=80, outdoor=0)["want_on"])
        self.assertTrue(simulate(indoor=80, outdoor=150)["want_on"])

    def test_room_sensor_unavailable_never_starts_from_outdoor(self):
        self.assertFalse(simulate(indoor="unavailable", outdoor=150)["want_on"])
        self.assertFalse(simulate(indoor="unavailable", outdoor=None)["want_on"])

    def test_old_indoor_never_starts_from_outdoor(self):
        s = simulate(indoor=150, outdoor=120, old_indoor=True)
        self.assertFalse(s["indoor_ok"])
        self.assertFalse(s["want_on"])

    def test_outdoor_staleness_does_not_block_start(self):
        self.assertTrue(simulate(indoor=80, outdoor=150, old_outdoor=True)["want_on"])
        self.assertTrue(simulate(indoor=100, outdoor=None)["want_on"])

    def test_minimum_runtime_10_minutes(self):
        self.assertTrue(simulate(indoor=35, outdoor=120, running=True, since_on=599)["want_on"])
        self.assertFalse(simulate(indoor=35, outdoor=120, running=True, since_on=600)["want_on"])

    def test_keep_running_when_outdoor_improves(self):
        self.assertTrue(simulate(indoor=60, outdoor=25, running=True)["want_on"])

    def test_fallback_stop_below_90_after_min_time(self):
        self.assertTrue(simulate(indoor="unavailable", outdoor=89, running=True, since_on=600)["want_on"])
        self.assertTrue(simulate(indoor="unavailable", outdoor=89, running=True, since_on=599)["want_on"])

    def test_missing_both_sensors_preserve_running_state(self):
        self.assertTrue(simulate(indoor="unknown", outdoor=None, running=True)["want_on"])
        self.assertFalse(simulate(indoor="unknown", outdoor=None, running=False)["want_on"])

    def test_manual_sleep_is_preserved_at_night(self):
        s = simulate(indoor=170, running=True, hour=22, current=4,
                     mode="Sleep", trend=15)
        self.assertTrue(s["want_on"])
        self.assertNotIn("select.select_option", s["calls"])
        self.assertNotIn("number.set_value", s["calls"])

    def test_sustained_high_pm_wakes_sleep_at_night_without_breaching_cap(self):
        for room in (0, 1):
            state = simulate(indoor=125, smoothed=110, running=True, hour=22,
                             mode="Sleep", current=8, level_age=20, room=room)
            self.assertTrue(state["wake_sleep_due_to_pm"])
            self.assertIn("select.select_option", state["calls"])
            self.assertIn("number.set_value", state["calls"])
            self.assertEqual(state["next_level"], 5)

    def test_sleep_preserved_for_brief_spike_or_incomplete_history(self):
        for raw, mean, coverage in ((130, None, 1.0), (130, 65, 1.0),
                                     (130, 115, 0.1), (95, 115, 1.0)):
            state = simulate(indoor=raw, smoothed=mean, smooth_coverage=coverage,
                             running=True, hour=22, mode="Sleep", current=4)
            self.assertFalse(state["wake_sleep_due_to_pm"])
            self.assertNotIn("select.select_option", state["calls"])

    def test_sleep_is_replaced_with_manual_in_daytime(self):
        s = simulate(indoor=170, running=True, hour=12, mode="Sleep")
        self.assertIn("select.select_option", s["calls"])

    def test_night_cap_immediately_when_current_above_five(self):
        s = simulate(indoor=170, running=True, hour=22, current=9, level_age=15)
        self.assertLessEqual(s["next_level"], 5)
        self.assertIn("number.set_value", s["calls"])

    def test_night_target_never_above_five(self):
        for indoor in [50, 99, 100, 200, 400]:
            self.assertLessEqual(simulate(indoor=indoor, hour=1)["target"], 5)

    def test_day_target_can_exceed_night_cap(self):
        self.assertGreater(simulate(indoor=200, hour=14)["target"], 5)

    def test_trend_increases_speed_by_one(self):
        s = simulate(indoor=75, trend=15, running=True, current=3)
        self.assertEqual(s["target"], 5)
        self.assertEqual(s["next_level"], 5)

    def test_trend_decreases_speed_by_one(self):
        s = simulate(indoor=75, trend=-15, running=True, current=3)
        self.assertEqual(s["target"], 3)
        self.assertEqual(s["next_level"], 3)

    def test_trend_requires_sufficient_coverage(self):
        s = simulate(indoor=75, trend=35, trend_coverage=0.1, running=True, current=3)
        self.assertEqual(s["target"], 4)

    def test_level_adjustment_min_interval(self):
        self.assertNotIn("number.set_value", simulate(indoor=85, smoothed=85, running=True, current=1, level_age=299)["calls"])
        self.assertIn("number.set_value", simulate(indoor=85, smoothed=85, running=True, current=1, level_age=300)["calls"])
        # Higher PM retains conservative 10-minute decay.
        self.assertNotIn("number.set_value", simulate(indoor=75, smoothed=75, running=True, current=8, level_age=599)["calls"])
        self.assertIn("number.set_value", simulate(indoor=75, smoothed=75, running=True, current=8, level_age=600)["calls"])

    def test_fast_fan_decrease_both_rooms(self):
        for room in (0, 1):
            with self.subTest(room=room):
                s = simulate(indoor=60, smoothed=60, running=True,
                             current=8, level_age=300, room=room)
                self.assertTrue(s["want_on"])
                self.assertTrue(s["fast_decrease"])
                self.assertEqual(s["target"], 3)
                self.assertEqual(s["next_level"], 6)
                self.assertIn("number.set_value", s["calls"])
                self.assertNotIn("number.set_value", simulate(
                    indoor=60, smoothed=60, running=True,
                    current=8, level_age=299, room=room)["calls"])
                self.assertEqual(simulate(
                    indoor=60, smoothed=60, running=True,
                    current=4, level_age=300, room=room)["next_level"], 3)

    def test_fast_fan_decrease_needs_reliable_low_pm(self):
        for args in (
            {"indoor": 75, "smoothed": 60},
            {"indoor": 60, "smoothed": 75},
            {"indoor": 60, "smoothed": None},
            {"indoor": 60, "smoothed": 60, "smooth_coverage": 0.2},
            {"indoor": 60, "smoothed": 60, "trend": 15},
        ):
            with self.subTest(args=args):
                s = simulate(running=True, current=8, level_age=300, **args)
                self.assertFalse(s["fast_decrease"])
                self.assertEqual(s["next_level"], 7)
                self.assertNotIn("number.set_value", s["calls"])
                self.assertIn("number.set_value", simulate(
                    running=True, current=8, level_age=600, **args)["calls"])

    def test_low_pm_still_uses_on_off_hysteresis(self):
        s = simulate(indoor=35, smoothed=35, running=True,
                     since_on=600, current=8, level_age=300)
        self.assertFalse(s["want_on"])
        self.assertIn("switch.turn_off", s["calls"])
        self.assertNotIn("number.set_value", s["calls"])

    def test_regular_start_waits_10_minutes_after_off(self):
        self.assertFalse(simulate(indoor=80, smoothed=80, outdoor=None, since_on=599)["want_on"])
        self.assertTrue(simulate(indoor=80, smoothed=80, outdoor=None, since_on=600)["want_on"])

    def test_room_a_only_filters_short_raw_pm_spikes(self):
        for raw in (99.9, 100, 113.3, 125, 133.2):
            with self.subTest(raw=raw):
                for since_on in (1, 900):
                    s = simulate(indoor=raw, smoothed=65, since_on=since_on, room=0)
                    self.assertFalse(s["want_on"])
                    self.assertNotIn("switch.turn_on", s["calls"])

    def test_room_b_original_immediate_on_at_100(self):
        for raw in (100, 113.3, 125, 133.2, 133.3, 200):
            with self.subTest(raw=raw):
                s = simulate(indoor=raw, smoothed=12, outdoor=None, since_on=1, room=1)
                self.assertTrue(s["want_on"])
                self.assertIn("switch.turn_on", s["calls"])
        self.assertFalse(simulate(indoor=99.9, smoothed=12, since_on=1, room=1)["want_on"])

    def test_room_a_emergency_at_20ug_bypasses_cooldown(self):
        for raw in (133.3, 134, 200):
            with self.subTest(raw=raw):
                s = simulate(indoor=raw, smoothed=12, outdoor=None, since_on=1, room=0)
                self.assertTrue(s["want_on"])
                self.assertIn("switch.turn_on", s["calls"])

    def test_emergency_triggers_are_room_scoped(self):
        triggers = [t for t in AUTOMATION["triggers"] if t["trigger"] == "numeric_state"]
        self.assertEqual(len(triggers), 2)
        self.assertEqual({t["entity_id"]: t["above"] for t in triggers}, {
            "sensor.air_indoor_pct_room_a": 133.2,
            "sensor.air_indoor_pct_room_b": 99.9,
        })
        rooms = AUTOMATION["actions"][0]["variables"]["rooms"]
        self.assertEqual([r["emergency_on_pm_pct"] for r in rooms], [133.3, 100])

    def test_sustained_pm_still_starts_both_rooms_through_smoothed_path(self):
        for room in (0, 1):
            with self.subTest(room=room):
                self.assertFalse(simulate(indoor=90, smoothed=85, since_on=599, room=room)["want_on"])
                self.assertTrue(simulate(indoor=90, smoothed=85, since_on=600, room=room)["want_on"])
                self.assertTrue(simulate(indoor=80, smoothed=80, since_on=600, room=room)["want_on"])

    def test_smoothing_filters_short_transient_start(self):
        self.assertFalse(simulate(indoor=90, smoothed=65, outdoor=None)["want_on"])
        self.assertTrue(simulate(indoor=90, smoothed=85, outdoor=None)["want_on"])
        self.assertFalse(simulate(indoor=50, smoothed=90, outdoor=None)["want_on"])

    def test_smoothing_filters_short_transient_stop(self):
        self.assertTrue(simulate(indoor=20, smoothed=50, running=True)["want_on"])
        self.assertTrue(simulate(indoor=50, smoothed=30, running=True)["want_on"])
        self.assertFalse(simulate(indoor=20, smoothed=30, running=True)["want_on"])

    def test_low_coverage_falls_back_to_raw_pm(self):
        s = simulate(indoor=90, smoothed=20, smooth_coverage=0.1, outdoor=None)
        self.assertTrue(s["want_on"])
        self.assertEqual(s["control_pm"], 90)

    def test_smoothing_used_for_base_speed(self):
        s = simulate(indoor=85, smoothed=65, running=True, current=2)
        self.assertEqual(s["base"], 3)
        self.assertEqual(s["target"], 3)

    def test_emergency_when_running_does_not_stop_on_low_average(self):
        self.assertTrue(simulate(indoor=110, smoothed=20, running=True)["want_on"])

    def test_two_minute_poll_and_five_minute_pm_sensors(self):
        t = AUTOMATION["triggers"]
        self.assertEqual(t[0]["minutes"], "/2")
        for room in AUTOMATION["actions"][0]["variables"]["rooms"]:
            self.assertTrue(room["smooth"].endswith("_5m"))
            self.assertTrue(room["trend"].endswith("_5m"))

    def test_pm70_comfort_escalation(self):
        self.assertEqual(AUTOMATION["actions"][0]["variables"]["comfort_pm_pct"], 70)
        for pm, base in ((35, 1), (50, 3), (69, 3), (70, 4),
                         (99, 4), (100, 6), (133, 6), (134, 10),
                         (149, 10), (150, 10), (200, 10)):
            s = simulate(indoor=pm, smoothed=pm, running=True, current=1, trend=0)
            self.assertEqual(s["base"], base, f"unexpected base for PM={pm}")

    def test_rising_five_minute_trend_adds_two_levels(self):
        s = simulate(indoor=80, smoothed=80, running=True, current=2,
                     trend=25, level_age=300)
        self.assertEqual(s["base"], 4)
        self.assertEqual(s["correction"], 2)
        self.assertEqual(s["target"], 6)
        self.assertEqual(s["next_level"], 4)
        self.assertIn("number.set_value", s["calls"])

    def test_emergency_raw_pm_bypasses_delayed_smoothing_for_fan_level(self):
        s = simulate(indoor=133.3, smoothed=25, running=False, since_on=5, outdoor=None)
        self.assertTrue(s["want_on"])
        self.assertEqual(s["base"], 10)
        self.assertEqual(s["next_level"], 10)
        self.assertIn("switch.turn_on", s["calls"])
        self.assertIn("number.set_value", s["calls"])

    def test_emergency_fan_escalates_without_5_min_speed_cooldown(self):
        s = simulate(indoor=125, smoothed=25, running=True, current=2, level_age=20)
        self.assertEqual(s["next_level"], 5)
        self.assertIn("number.set_value", s["calls"])

    def test_night_cap_still_limits_new_aggressive_profile(self):
        s = simulate(indoor=150, smoothed=150, trend=35,
                     running=False, hour=22)
        self.assertEqual(s["target"], 5)

    def test_exact_integer_pm2_5_boundaries_survive_one_decimal_index_rounding(self):
        self.assertFalse(simulate(indoor=79.9, smoothed=79.9)["want_on"])
        self.assertTrue(simulate(indoor=80.0, smoothed=80.0)["want_on"])
        self.assertFalse(simulate(indoor=46.7, smoothed=46.7, running=True)["want_on"])
        self.assertTrue(simulate(indoor=46.8, smoothed=46.8, running=True)["want_on"])
        self.assertEqual(simulate(indoor=133.3, smoothed=133.3, hour=12)["target"], 10)

    def test_20ug_emergency_speed_is_immediate_and_night_capped(self):
        self.assertEqual(simulate(indoor=133.4, smoothed=133.4, hour=12)["target"], 10)
        self.assertEqual(simulate(indoor=133.4, smoothed=133.4, hour=22)["target"], 5)

    def test_command_errors_do_not_abort_room_loop(self):
        actions = AUTOMATION["actions"][1]["repeat"]["sequence"][0]["then"]
        calls = [a for step in actions for a in step.get("then", [])
                 if isinstance(a, dict) and a.get("action", "").startswith(("switch.", "select.", "number."))]
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(a.get("continue_on_error") is True for a in calls))

    def test_per_room_disabled_never_calls_purifier(self):
        for room in (0, 1):
            s = simulate(indoor=200, outdoor=200, enabled=False, room=room)
            self.assertEqual(s["calls"], [])

    def test_each_room_has_own_enable_entity(self):
        rooms = AUTOMATION["actions"][0]["variables"]["rooms"]
        self.assertNotEqual(rooms[0]["enabled"], rooms[1]["enabled"])
        self.assertEqual(AUTOMATION["conditions"][0]["entity_id"], "input_boolean.air_manual_override")


if __name__ == "__main__":
    unittest.main()
