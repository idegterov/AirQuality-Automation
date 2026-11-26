#!/usr/bin/env python3
"""Small, allowlisted 5-minute air telemetry history inside the HA /config bind mount.

Reads ONLY Home Assistant Recorder, does not query Xiaomi/Airly or send commands.
No third-party packages, daemon, host cron, or additional Docker container.
"""
import argparse
import csv
import io
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

RECORDER = "/config/home-assistant_v2.db"
STORE = "/config/telemetry/air-history.sqlite"
SETTINGS_PATH = Path(__file__).with_name("settings.json")
SETTINGS = json.loads(SETTINGS_PATH.read_text()) if SETTINGS_PATH.is_file() else {}
retention = SETTINGS.get("retention_days", 10)
if isinstance(retention, bool) or not isinstance(retention, int) or not 1 <= retention <= 30:
    raise ValueError("invalid telemetry retention")
RETENTION_SECONDS = retention * 86400
DISPLAY_TIMEZONE = ZoneInfo(SETTINGS.get("time_zone", "UTC"))
ROOM_ENTITIES = SETTINGS.get("rooms", {})
MAX_STORE_BYTES = 20 * 1024 * 1024
PERIOD_SECONDS = 300
ROOMS = {
    "room_b": ("cgllc_sg_example_b_cgdn1", "xiaomi_sg_example_b_cpa4"),
    "room_a": ("cgllc_sg_example_a_cgdn1", "xiaomi_sg_example_a_cpa4"),
}
Q_SENSORS = {
    "indoor_pm25": "pm2_5_density_p_3_4",
    "indoor_pm10": "pm10_density_p_3_5",
    "indoor_co2": "co2_density_p_3_8",
    "indoor_temp_c": "temperature_p_3_7",
    "indoor_rh_pct": "relative_humidity_p_3_1",
}
FAN_SENSORS = {
    "purifier_on": ("switch", "on_p_2_1"),
    "fan_level": ("number", "favorite_level_p_9_11"),
    "fan_mode": ("select", "mode_p_2_4"),
}
SHARED = {
    "outdoor_airly": "sensor.airly_outdoor_pm_pct",
    "outdoor_meteo": "sensor.open_meteo_wind",
    "manual_override": "input_boolean.air_manual_override",
}
FIELDS = [
    "bucket_utc", "sampled_utc", "room",
    "indoor_pm25", "indoor_pm25_reported_utc",
    "indoor_pm10", "indoor_pm10_reported_utc",
    "indoor_co2", "indoor_co2_reported_utc",
    "indoor_temp_c", "indoor_temp_c_reported_utc",
    "indoor_rh_pct", "indoor_rh_pct_reported_utc",
    "purifier_pm25", "purifier_pm25_reported_utc", "purifier_pm25_entity",
    "purifier_on", "purifier_on_reported_utc",
    "fan_level", "fan_level_reported_utc", "fan_mode",
    "automation_enabled", "manual_override",
    "outdoor_pm1", "outdoor_pm25", "outdoor_pm10",
    "outdoor_temp_c", "outdoor_airly_status", "outdoor_meteo_status",
    "outdoor_airly_reported_utc", "outdoor_meteo_reported_utc",
]
NUMERIC_RANGES = {
    "indoor_pm25": (0, 2000), "indoor_pm10": (0, 2000),
    "indoor_co2": (200, 10000), "indoor_temp_c": (-50, 70),
    "indoor_rh_pct": (0, 100), "purifier_pm25": (0, 2000),
    "fan_level": (0, 100), "outdoor_pm1": (0, 2000),
    "outdoor_pm25": (0, 2000), "outdoor_pm10": (0, 2000),
    "outdoor_temp_c": (-50, 70),
}


def number(raw, field):
    try:
        x = float(raw)
    except (ValueError, TypeError, OverflowError):
        return None
    lo, hi = NUMERIC_RANGES[field]
    return round(x, 2) if math.isfinite(x) and lo <= x <= hi else None


def current_value(record, field):
    if not record:
        return None
    return number(record[0], field)


def timestamp(record):
    if not record:
        return None
    return int(record[1]) if record[1] is not None else None


def enum(record, choices):
    return record[0] if record and record[0] in choices else None


def attr(record, path):
    if not record or not record[2]:
        return None
    try:
        root = json.loads(record[2])
        for key in path:
            root = root[key]
        return root
    except (ValueError, TypeError, KeyError, IndexError):
        return None


def airly_pollutant(record, name, field):
    current = attr(record, ("current", "values"))
    if not isinstance(current, list):
        return None
    for item in current:
        if isinstance(item, dict) and item.get("name") == name:
            return number(item.get("value"), field)
    return None


def configured_entity(room, field, fallback):
    keys = {"indoor_pm25": "pm25", "indoor_pm10": "pm10", "indoor_co2": "co2",
            "indoor_temp_c": "temperature", "indoor_rh_pct": "humidity",
            "purifier_on": "purifier", "fan_level": "level", "fan_mode": "mode"}
    return ROOM_ENTITIES.get(room, {}).get(keys[field], fallback)


def entity_map():
    ids = set(SHARED.values())
    for room, (q, fan) in ROOMS.items():
        ids.update(configured_entity(room, field, "sensor." + q + "_" + suffix)
                   for field, suffix in Q_SENSORS.items())
        ids.update(configured_entity(room, field, kind + "." + fan + "_" + suffix)
                   for field, (kind, suffix) in FAN_SENSORS.items())
        ids.add("input_boolean.air_automation_" + room + "_enabled")
    return ids


def read_recorder(db_path, now):
    conn = sqlite3.connect("file:" + str(db_path) + "?mode=ro", uri=True, timeout=3)
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=3000")
        columns = {x[1] for x in conn.execute("PRAGMA table_info(states)")}
        required = {"state_id", "metadata_id", "last_updated_ts", "state", "attributes_id"}
        if not required.issubset(columns):
            raise RuntimeError("unexpected Home Assistant Recorder schema")
        reported = "COALESCE(s.last_reported_ts, s.last_updated_ts)" if "last_reported_ts" in columns else "s.last_updated_ts"
        ids = entity_map()
        metadata = conn.execute("SELECT metadata_id, entity_id FROM states_meta").fetchall()
        # Xiaomi 4 Compact PM sensor is discovered from its existing HA entity; never guess a p_X_Y suffix.
        found = {}
        for room, (_, fan) in ROOMS.items():
            pattern = re.compile(r"^sensor\." + re.escape(fan) + r"_.*(?:pm2_5|pm25|pm_2_5).*")
            candidates = sorted(entity for _, entity in metadata if pattern.match(entity))
            found[room] = (ROOM_ENTITIES[room].get("purifier_pm25") if room in ROOM_ENTITIES
                           else candidates[0] if len(candidates) == 1 else None)
            if found[room]:
                ids.add(found[room])
        meta = {eid: mid for mid, eid in metadata if eid in ids}
        result = {}
        query = (f"SELECT s.state, {reported}, a.shared_attrs "
                 "FROM states s LEFT JOIN state_attributes a ON a.attributes_id = s.attributes_id "
                 "WHERE s.metadata_id = ? AND s.last_updated_ts <= ? "
                 "ORDER BY s.last_updated_ts DESC, s.state_id DESC LIMIT 1")
        for eid, mid in meta.items():
            row = conn.execute(query, (mid, now)).fetchone()
            if row:
                # Values from Recorder have state timestamps, not necessarily a verified device refresh.
                result[eid] = row
        return result, found
    finally:
        conn.close()


def make_rows(recorder, discovered, now):
    airly_raw = recorder.get(SHARED["outdoor_airly"])
    meteo_raw = recorder.get(SHARED["outdoor_meteo"])
    # Do not accidentally use old attributes retained on an unavailable HA state.
    airly = airly_raw if airly_raw and airly_raw[0] not in ("unknown", "unavailable") else None
    meteo = meteo_raw if meteo_raw and meteo_raw[0] not in ("unknown", "unavailable") else None
    shared = {
        "outdoor_pm1": airly_pollutant(airly, "PM1", "outdoor_pm1"),
        "outdoor_pm25": airly_pollutant(airly, "PM25", "outdoor_pm25"),
        "outdoor_pm10": airly_pollutant(airly, "PM10", "outdoor_pm10"),
        "outdoor_temp_c": number(attr(meteo, ("current", "temperature_2m")), "outdoor_temp_c"),
        "outdoor_airly_status": "available" if airly else "unavailable",
        "outdoor_meteo_status": "available" if meteo else "unavailable",
        "outdoor_airly_reported_utc": timestamp(airly_raw),
        "outdoor_meteo_reported_utc": timestamp(meteo_raw),
        "manual_override": enum(recorder.get(SHARED["manual_override"]), ("on", "off")),
    }
    for room, (q, fan) in ROOMS.items():
        row = {"bucket_utc": now // PERIOD_SECONDS * PERIOD_SECONDS,
               "sampled_utc": now, "room": room, **shared}
        for field, suffix in Q_SENSORS.items():
            rec = recorder.get(configured_entity(room, field, "sensor." + q + "_" + suffix))
            row[field] = current_value(rec, field)
            row[field + "_reported_utc"] = timestamp(rec)
        sensor_entity = discovered.get(room)
        rec = recorder.get(sensor_entity) if sensor_entity else None
        row["purifier_pm25_entity"] = sensor_entity
        row["purifier_pm25"] = current_value(rec, "purifier_pm25")
        row["purifier_pm25_reported_utc"] = timestamp(rec)
        for field, (kind, suffix) in FAN_SENSORS.items():
            rec = recorder.get(configured_entity(room, field, kind + "." + fan + "_" + suffix))
            row[field] = (enum(rec, ("on", "off")) if field == "purifier_on"
                          else enum(rec, ("Manual", "Auto", "Sleep", "Favorite")) if field == "fan_mode"
                          else current_value(rec, "fan_level"))
            if field in ("purifier_on", "fan_level"):
                row[field + "_reported_utc"] = timestamp(rec)
        row["automation_enabled"] = enum(
            recorder.get("input_boolean.air_automation_" + room + "_enabled"), ("on", "off"))
        yield row


def connect_store(db):
    path = Path(db)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    if shutil.disk_usage(path.parent).free < 100 * 1024 * 1024:
        raise RuntimeError("low disk space (<100 MiB free); telemetry sampling refused")
    if path.exists() and path.stat().st_size > MAX_STORE_BYTES:
        raise RuntimeError("telemetry storage exceeds safety cap (20 MiB); sampling stopped")
    conn = sqlite3.connect(str(path), timeout=3)
    conn.execute("PRAGMA busy_timeout=3000")
    conn.execute("CREATE TABLE IF NOT EXISTS samples (" +
                 ", ".join(f"{name} TEXT" if name in (
                     "room", "purifier_pm25_entity", "purifier_on",
                     "fan_mode", "automation_enabled", "manual_override",
                     "outdoor_airly_status", "outdoor_meteo_status"
                 ) else f"{name} REAL" if name in NUMERIC_RANGES else f"{name} INTEGER"
                 for name in FIELDS) + ", PRIMARY KEY(bucket_utc, room))")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_time ON samples(bucket_utc)")
    os.chmod(path, 0o600)
    return conn


def sample(recorder_db=RECORDER, db=STORE, now=None):
    now = int(time.time() if now is None else now)
    values, sensors = read_recorder(recorder_db, now)
    rows = list(make_rows(values, sensors, now))
    conn = connect_store(db)
    try:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO samples (" + ",".join(FIELDS) + ") VALUES (" +
                ",".join("?" for _ in FIELDS) + ")",
                [[row.get(name) for name in FIELDS] for row in rows],
            )
            conn.execute("DELETE FROM samples WHERE bucket_utc < ?", (now - RETENTION_SECONDS,))
        # Controller v4 shadow is advisory only; no device/network calls.
        # Keep existing telemetry successful if one or both room evaluators fail.
        try:
            from shadow_v4_runner import evaluate
            evaluate(rows, recorder_db, Path(db).parent)
        except ImportError:
            pass  # Shadow package is intentionally optional until deployed.
        except Exception as error:
            print("shadow_v4 sampler_error=" + type(error).__name__, file=sys.stderr)
        return len(rows)
    finally:
        conn.close()


def export(db, hours, out):
    if not (1 <= hours <= 240):
        raise ValueError("hours must be in 1..240")
    # Export is read-only; it cannot create a missing database.
    conn = sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True, timeout=3)
    try:
        conn.execute("PRAGMA query_only=ON")
        writer = csv.writer(out)
        writer.writerow(["sample_time_utc", "sample_time_utc"] + FIELDS)
        threshold = int(time.time()) - hours * 3600
        for row in conn.execute(
            "SELECT " + ",".join(FIELDS) +
            " FROM samples WHERE bucket_utc >= ? ORDER BY bucket_utc, room", (threshold,)
        ):
            observed = datetime.fromtimestamp(row[FIELDS.index("sampled_utc")], timezone.utc)
            writer.writerow([observed.astimezone(DISPLAY_TIMEZONE).isoformat(),
                             observed.isoformat()] +
                            ["" if x is None else x for x in row])
    finally:
        conn.close()


def status(db):
    path = Path(db)
    if not path.exists():
        return {"installed": False, "samples": 0, "bytes": 0}
    conn = sqlite3.connect("file:" + str(path) + "?mode=ro", uri=True, timeout=3)
    try:
        count, oldest, newest = conn.execute(
            "SELECT COUNT(*), MIN(bucket_utc), MAX(bucket_utc) FROM samples").fetchone()
        return {"installed": True, "samples": count, "oldest_utc": oldest,
                "newest_utc": newest, "bytes": path.stat().st_size}
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("sample", "export", "status"))
    parser.add_argument("--recorder", default=RECORDER)
    parser.add_argument("--db", default=STORE)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    if args.command == "sample":
        print(json.dumps({"rows": sample(args.recorder, args.db)}))
    elif args.command == "export":
        export(args.db, args.hours, sys.stdout)
    else:
        print(json.dumps(status(args.db)))


if __name__ == "__main__":
    main()
