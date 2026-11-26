"""Acceptance of timed controller and advisory behavior in disposable synthetic HA."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import time

import ha_demo_smoke as ha

ROOT = Path(__file__).resolve().parents[1]


def prepare(output):
    sys.path.insert(0, str(ROOT / "scripts"))
    import demo
    settings = json.loads((ROOT / "settings.example.json").read_text())
    now = datetime.now(timezone.utc)
    settings["quiet_hours"] = {
        "start": (now - timedelta(hours=1)).strftime("%H:%M"),
        "end": (now + timedelta(hours=2)).strftime("%H:%M")}
    demo.build_demo(Path(output), settings)


def get_state(entity):
    return ha.req("/api/states/" + entity)


def set_number(room, field, value):
    ha.service("input_number", "set_value", "input_number.demo_" + room + "_" + field, value=value)


def set_clock(entity, timestamp):
    ha.service("input_datetime", "set_datetime", entity, timestamp=timestamp)


def clock_value(entity):
    return datetime.fromisoformat(ha.state(entity)).replace(tzinfo=timezone.utc).timestamp()


def trigger(automation_id):
    entity = next(s["entity_id"] for s in ha.req("/api/states")
                  if s["entity_id"].startswith("automation.")
                  and s["attributes"].get("id") == automation_id)
    ha.service("automation", "trigger", entity, skip_condition=False)


async def notices():
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        async with session.ws_connect(ha.BASE.replace("http://", "ws://") + "/api/websocket") as ws:
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": ha.TOKEN})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, "type": "persistent_notification/get"})
            response = await ws.receive_json()
            assert response["success"]
            return response["result"]


def has_notice(fragment):
    return any(fragment in item["message"] for item in asyncio.run(notices()))


def telemetry_matches():
    try:
        with sqlite3.connect("file:/config/telemetry/air-history.sqlite?mode=ro", uri=True) as db:
            rows = db.execute("SELECT room, indoor_pm25, indoor_co2 FROM samples").fetchall()
        return (any(room == "room_a" and pm in (3, 4) and co2 == 1300 for room, pm, co2 in rows)
                and any(room == "room_b" and pm in (10, 11) and co2 == 650 for room, pm, co2 in rows))
    except sqlite3.Error:
        return False


def run():
    ha.wait_for(lambda: isinstance(ha.req("/api/onboarding"), list), 120)
    user = ha.req("/api/onboarding/users", {"client_id":ha.BASE+"/","name":"Synthetic Demo",
        "username":"demo","password":secrets.token_urlsafe(24),"language":"en"})
    auth = ha.req("/auth/token", {"grant_type":"authorization_code","code":user["auth_code"],
        "client_id":ha.BASE+"/"}, form=True)
    ha.TOKEN = auth["access_token"]
    ha.wait_for(lambda: ha.state("input_select.airly_outdoor_alert_status") == "good", 90)
    a, b = "room_a", "room_b"
    a_power, b_power = "switch.demo_room_a_purifier", "switch.demo_room_b_purifier"
    a_enabled, b_enabled = "input_boolean.air_automation_room_a_enabled", "input_boolean.air_automation_room_b_enabled"
    a_alert, b_alert = "input_datetime.air_command_alert_room_a_last", "input_datetime.air_command_alert_room_b_last"
    for helper in (a_alert, b_alert):
        set_clock(helper, 0)
    ha.service("input_boolean", "turn_on", a_enabled)
    set_number(a, "pm25", 30)
    ha.wait_for(lambda: ha.state(a_power) == "on")
    ha.wait_for(lambda: float(ha.state("number.demo_room_a_level")) == 5)
    assert ha.state(b_power) == "off"
    started = time.monotonic()
    ha.service("input_select", "select_option", "input_select.demo_room_b_mode", option="Sleep")
    ha.service("input_boolean", "turn_on", b_enabled)
    set_number(b, "pm25", 30)
    ha.wait_for(lambda: ha.state(b_power) == "on")
    assert ha.state("select.demo_room_b_mode") == "Sleep"
    print("Actual quiet-hours cap, brief-spike Sleep preservation and room independence: PASS", flush=True)
    ha.service("input_select", "select_option", "input_select.demo_room_b_mode", option="Manual")
    set_number(a, "pm25", 3)
    set_number(a, "pm10", 9)
    set_number(a, "co2", 1300)
    set_number(b, "pm25", 11)
    set_number(b, "pm10", 20)
    # A real failing verification event without sending any device command.
    ha.req("/api/events/air_purifier_command_sent", {
        "room": b_enabled, "purifier": b_power, "mode_entity":"select.demo_room_b_mode",
        "level_entity":"number.demo_room_b_level","alert_last": b_alert,
        "verify_power":True,"power_expected":"off","verify_mode":False,
        "verify_level":False,"level_expected":5})
    ha.wait_for(lambda: clock_value(b_alert) > 0, 85)
    assert has_notice("Purifier command not confirmed")
    assert clock_value(a_alert) == 0
    trigger("air_outdoor_ventilation")
    assert ha.state(a_power) == "on" and ha.state(b_power) == "on"
    print("Actual asynchronous timeout, successful independent feedback and minimum runtime: PASS", flush=True)
    # Keep both synthetic sensor sources fresh, without altering controller timing.
    toggle = False
    co2_checked = False
    while time.monotonic() - started < 650:
        toggle = not toggle
        set_number(a, "pm25", 4 if toggle else 3)
        set_number(a, "pm10", 10 if toggle else 9)
        set_number(b, "pm25", 10 if toggle else 11)
        set_number(b, "pm10", 21 if toggle else 20)
        if not co2_checked and time.monotonic() - started >= 330:
            ha.wait_for(lambda: has_notice("Ventilation reminder — Room A"), 45)
            assert not has_notice("Ventilation reminder — Room B")
            co2_checked = True
            print("Actual five-minute CO2 advisory, scoped to the elevated room: PASS", flush=True)
        time.sleep(20)
    assert co2_checked
    trigger("air_outdoor_ventilation")
    ha.wait_for(lambda: ha.state(a_power) == "off", 90)
    assert ha.state(b_power) == "on"
    print("Actual minimum elapsed runtime, low-PM deactivation and hysteresis hold: PASS", flush=True)
    ha.req("/api/services/shell_command/air_telemetry_sample", {})
    ha.wait_for(telemetry_matches, 60)
    print("Actual Recorder-backed telemetry contains independent synthetic room mappings: PASS", flush=True)
    # Exercise window-risk branches with real trend data and an explicitly seeded elapsed helper.
    ha.service("input_boolean", "turn_off", b_enabled)
    set_number(b, "level", 5)
    # The unchanged synthetic CO2 sample has expired during the real ten-minute run.
    # Publish a fresh low-CO2 reading; do not bypass the production freshness guard.
    set_number(b, "co2", 651)
    ha.wait_for(lambda: ha.state("sensor.air_co2_effective_room_b") in ("651", "651.0"))
    ha.service("input_number", "set_value", "input_number.demo_outdoor_pm25", value=32)
    ha.wait_for(lambda: ha.state("input_select.airly_outdoor_alert_status") == "bad")
    trend = "sensor.air_pm25_effective_trend_room_b_10m"
    ha.wait_for(lambda: float(get_state(trend)["attributes"].get("age_coverage_ratio", 0)) >= 0.5
                and float(ha.state(trend)) >= -1, 120)
    since = "input_datetime.air_window_risk_room_b_since"
    last = "input_datetime.air_window_alert_room_b_last"
    set_clock(since, 0)
    set_clock(last, 0)
    trigger("air_window_risk_room_b_telegram")
    ha.wait_for(lambda: clock_value(since) > 0)
    assert clock_value(last) == 0
    set_clock(since, time.time() - 601)
    trigger("air_window_risk_room_b_telegram")
    ha.wait_for(lambda: clock_value(last) > 0)
    assert has_notice("Check the window — Room B")
    ha.service("input_number", "set_value", "input_number.demo_outdoor_pm25", value=18)
    ha.wait_for(lambda: ha.state("input_select.airly_outdoor_alert_status") == "good")
    trigger("air_window_risk_room_b_telegram")
    ha.wait_for(lambda: clock_value(since) == 0)
    assert ha.state(a_power) == "off" and ha.state(b_power) == "on"
    print("Actual window-risk start, elapsed-helper confirmation, notification and reset: PASS", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(sys.argv[2])
    elif sys.argv[1] == "run":
        run()
    else:
        raise SystemExit("Use prepare or run")
