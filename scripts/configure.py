#!/usr/bin/env python3
"""Build a new, local two-room Home Assistant runtime from explicit settings."""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "pm25": ("sensor", "pm2_5_density_p_3_4"),
    "pm10": ("sensor", "pm10_density_p_3_5"),
    "co2": ("sensor", "co2_density_p_3_8"),
    "temperature": ("sensor", "temperature_p_3_7"),
    "humidity": ("sensor", "relative_humidity_p_3_1"),
    "purifier": ("switch", "on_p_2_1"),
    "mode": ("select", "mode_p_2_4"),
    "level": ("number", "favorite_level_p_9_11"),
}
ROOMS = ("room_a", "room_b")


def reference(room, field):
    domain, suffix = FIELDS[field]
    letter = room[-1]
    prefix = ("xiaomi_sg_example_" + letter + "_cpa4" if field in ("purifier", "mode", "level")
              else "cgllc_sg_example_" + letter + "_cgdn1")
    return domain + "." + prefix + "_" + suffix


def entity(value, domain, optional=False):
    if optional and value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(domain + r"\.[a-z0-9_]+", value):
        raise ValueError("invalid entity ID or domain")
    return value


def minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("quiet hours must use HH:MM")
    h, m = map(int, value.split(":"))
    return h * 60 + m


def threshold(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("threshold must be numeric")
    n = Decimal(str(value))
    if not n.is_finite() or not 0 < n <= 1000 or n != n.quantize(Decimal("0.1")):
        raise ValueError("threshold must have at most one decimal place and be within (0,1000]")
    return n


def https_url(value):
    if not isinstance(value, str):
        raise ValueError("provider URL must be a string")
    url = urlparse(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("provider URL must be HTTPS without embedded credentials")
    return value


def validate(settings):
    if settings.get("schema") != 1 or set(settings["rooms"]) != set(ROOMS):
        raise ValueError("expected schema 1 with room_a and room_b")
    home = settings["home"]
    ZoneInfo(home["time_zone"])
    if not re.fullmatch(r"[A-Z]{2}", home["country"]) or not re.fullmatch(r"[A-Z]{3}", home["currency"]):
        raise ValueError("invalid country or currency")
    start = threshold(settings["control"]["start_percent"])
    stop = threshold(settings["control"]["stop_percent"])
    if not stop < start:
        raise ValueError("stop must be lower than start")
    minutes(settings["quiet_hours"]["start"])
    minutes(settings["quiet_hours"]["end"])
    days = settings["telemetry"]["retention_days"]
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
        raise ValueError("telemetry retention must be 1..30 days")
    entity(settings["notifications"]["entity"], "notify", optional=True)
    providers = settings["providers"]
    if providers["airly"] is not None:
        https_url(providers["airly"]["url"])
        if not isinstance(providers["airly"]["api_key"], str) or not providers["airly"]["api_key"].strip():
            raise ValueError("Airly API key required when enabled")
    if providers["weather"] is not None:
        https_url(providers["weather"]["url"])
    used, ble = set(), set()
    for room in ROOMS:
        r = settings["rooms"][room]
        if not isinstance(r["name"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]{0,39}", r["name"]):
            raise ValueError("room name must be 1..40 ASCII letters, numbers, spaces or hyphens")
        if threshold(r["emergency_start_percent"]) < start:
            raise ValueError("emergency start must not be below normal start")
        for field, (domain, _) in FIELDS.items():
            value = entity(r[field], domain)
            if value in used:
                raise ValueError("entity mappings must be independent")
            used.add(value)
        entity(r["filter"], "sensor", optional=True)
        entity(r["purifier_pm25"], "sensor", optional=True)
        address = r["ble_device"]
        if address is not None:
            if not isinstance(address, str) or not re.fullmatch(r"(?:[A-Fa-f0-9]{2}:){5}[A-Fa-f0-9]{2}", address):
                raise ValueError("invalid BLE device")
            if address.upper() in ble:
                raise ValueError("BLE device must belong to only one room")
            ble.add(address.upper())


def replace_exact(source, old, new, count):
    if source.count(old) != count:
        raise ValueError("reference template changed; review required")
    return source.replace(old, new)


def render_automations(source, settings):
    start = minutes(settings["quiet_hours"]["start"])
    end = minutes(settings["quiet_hours"]["end"])
    minute = "(now().hour * 60 + now().minute)"
    night = ("false" if start == end else
             f"{minute} >= {start} and {minute} < {end}" if start < end else
             f"{minute} >= {start} or {minute} < {end}")
    source = replace_exact(source, "{{ now().hour >= 22 or now().hour < 7 }}", "{{ " + night + " }}", 3)
    source = replace_exact(source, "start_pm_pct: 80", "start_pm_pct: " + str(threshold(settings["control"]["start_percent"])), 1)
    source = replace_exact(source, "stop_pm_pct: 46.7", "stop_pm_pct: " + str(threshold(settings["control"]["stop_percent"])), 1)
    thresholds = [threshold(settings["rooms"][room]["emergency_start_percent"]) for room in ROOMS]
    for pattern, values in ((r"(?m)^([ \t]+above: )(?:133\.2|99\.9)$", [n - Decimal("0.1") for n in thresholds]),
                            (r"(?m)^([ \t]+emergency_on_pm_pct: )(?:133\.3|100)$", thresholds)):
        matches = list(re.finditer(pattern, source))
        if len(matches) != 2:
            raise ValueError("emergency template changed; review required")
        it = iter(values)
        source = re.sub(pattern, lambda m: m.group(1) + str(next(it)), source)
    # Local notifications are the default, with optional explicitly selected HA notify entity.
    dest = settings["notifications"]["entity"]
    source = re.sub(r"(?m)^(\s*)- action: telegram_bot\.send_message$",
                    lambda m: m.group(1) + "- action: " + ("notify.send_message" if dest else "persistent_notification.create")
                    + ("\n" + m.group(1) + "  target:\n" + m.group(1) + "    entity_id: " + dest if dest else ""),
                    source)
    source = re.sub(r"(?m)^\s*(?:parse_mode: (?:plain_text|html)|disable_web_page_preview: true)\n", "", source)
    source = source.replace("<b>", "").replace("</b>", "").replace("Notify Telegram", "Notify locally")
    return source


def render_providers(source, providers):
    begin = source.index("\nrest:\n")
    end = source.index("\n# Five-minute indoor PM change", begin)
    block = source[begin:end]
    split = block.index("  # Wind is not in Airly")
    airly = block[len("\nrest:\n"):split] if providers["airly"] else ""
    weather = block[split:] if providers["weather"] else ""
    return source[:begin] + ("\nrest:\n" + airly + weather if airly or weather else "\n") + source[end:]


def mqtt_config(settings):
    sensors = []
    for room in ROOMS:
        address = settings["rooms"][room]["ble_device"]
        if not address:
            continue
        slug = address.replace(":", "").lower()
        topic = "air-automation/shadow/qingping/" + slug
        for metric, unit in (("pm25", "µg/m³"), ("pm10", "µg/m³"), ("co2", "ppm")):
            name = "Qingping BLE Shadow " + room.replace("_", " ") + " " + metric
            sensors.append({"name": name, "unique_id": "airquality_" + room + "_" + metric,
                            "default_entity_id": "sensor.qingping_ble_shadow_" + room + "_" + metric,
                            "state_topic": topic + "/state",
                            "value_template": "{{ value_json.values." + metric + " }}",
                            "availability": [{"topic": "air-automation/shadow/qingping/collector/availability"},
                                             {"topic": topic + "/availability"}],
                            "availability_mode": "all", "expire_after": 90,
                            "unit_of_measurement": unit})
    return {"sensor": sensors} if sensors else None



def dashboard_config(settings):
    cards = [{"type": "custom:air-quality-card", "entity": "sensor.airly_outdoor_pm_pct",
              "wind": "sensor.open_meteo_wind", "location": "Outdoor station",
              "time_zone": settings["home"]["time_zone"]}]
    for room in ROOMS:
        r = settings["rooms"][room]
        cards.append({"type": "custom:room-air-card", "name": r["name"],
                      "fan": r["purifier"], "level": r["level"], "mode": r["mode"],
                      "automation": "input_boolean.air_automation_" + room + "_enabled",
                      "temperature": r["temperature"], "humidity": r["humidity"],
                      "co2": "sensor.air_co2_effective_" + room,
                      "pm25": "sensor.air_pm25_effective_" + room, "pm10": r["pm10"],
                      "filter": r["filter"] or "sensor.airquality_filter_unavailable",
                      "outdoor": "sensor.airly_outdoor_pm_pct"})
    cards.append({"type": "entities", "title": "Automation controls", "entities": [
        "input_boolean.air_manual_override", "input_boolean.air_ble_first_room_a",
        "input_boolean.air_ble_first_room_b"]})
    return {"title": "AirQuality Automation", "views": [
        {"title": "Air quality", "path": "overview", "cards": cards}]}


def build(settings, output, root=ROOT):
    validate(settings)
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise ValueError("output must be a new directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".airquality-", dir=output.parent) as tmp:
        stage = Path(tmp) / "runtime"
        shutil.copytree(root / "config", stage)
        mappings = {reference(room, field): settings["rooms"][room][field] for room in ROOMS for field in FIELDS}
        pattern = re.compile("|".join(re.escape(x) for x in sorted(mappings, key=len, reverse=True)))
        for file in stage.rglob("*"):
            if not file.is_file():
                continue
            content = file.read_text(encoding="utf-8")
            if file.name == "automations.yaml":
                content = render_automations(content, settings)
            if file.name == "configuration.yaml":
                content = render_providers(content, settings["providers"])
                mqtt = mqtt_config(settings)
                if mqtt:
                    content += "\nmqtt: !include mqtt.yaml\n"
                    (stage / "mqtt.yaml").write_text(json.dumps(mqtt, ensure_ascii=False, indent=2) + "\n")
            content = pattern.sub(lambda m: mappings[m.group(0)], content)
            names = {"Room " + room[-1].upper(): settings["rooms"][room]["name"] for room in ROOMS}
            # Preserve stable entity IDs derived from internal HA sensor names.
            if file.name != "configuration.yaml":
                content = re.sub(r"Room [AB](?![A-Za-z])", lambda m: names[m.group(0)], content)
            file.write_text(content, encoding="utf-8")
        (stage / "dashboard.yaml").write_text(json.dumps(dashboard_config(settings), ensure_ascii=False, indent=2) + "\n")
        home, providers = settings["home"], settings["providers"]
        secrets = {"home_time_zone": home["time_zone"], "home_country": home["country"], "home_currency": home["currency"]}
        if providers["airly"]:
            secrets.update(airly_resource_url=providers["airly"]["url"], airly_api_key=providers["airly"]["api_key"])
        if providers["weather"]:
            secrets["weather_resource_url"] = providers["weather"]["url"]
        secret_file = stage / "secrets.yaml"
        secret_file.write_text(json.dumps(secrets, indent=2) + "\n")
        secret_file.chmod(0o600)
        telemetry = stage / "telemetry"
        telemetry.mkdir(mode=0o700)
        shutil.copyfile(root / "scripts/air-telemetry.py", telemetry / "air-telemetry.py")
        telemetry_settings = {"time_zone": home["time_zone"], "retention_days": settings["telemetry"]["retention_days"],
                              "rooms": {room: {k: settings["rooms"][room][k] for k in (*FIELDS, "purifier_pm25")} for room in ROOMS}}
        (telemetry / "settings.json").write_text(json.dumps(telemetry_settings, indent=2) + "\n")
        (telemetry / "settings.json").chmod(0o600)
        if output.exists() or output.is_symlink():
            raise ValueError("output appeared during configuration")
        stage.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("runtime"))
    args = parser.parse_args()
    try:
        build(json.loads(args.settings.read_text()), args.output)
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError):
        parser.exit(1, "Configuration rejected. Check local settings; details suppressed to protect private values.\n")
    print("New local runtime created. Validate before connecting devices.")


if __name__ == "__main__":
    main()
