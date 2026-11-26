#!/usr/bin/env python3
"""Read-only Qingping CGDN1 BLE collector; no pairing, GATT, or device control."""
from __future__ import annotations

import argparse
import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import resource
import signal
import ssl
import struct
import threading
import time
from typing import Any

from qingping_ble_storage import DIAGNOSTICS_BUDGET, DurableOutbox, HistoryStore, METRICS

FDCD_UUID = "0000fdcd-0000-1000-8000-00805f9b34fb"
FIELDS = METRICS

LIMITS = {"pm25": (0, 2000), "pm10": (0, 2000), "co2": (200, 10000),
          "temperature": (-40, 85), "humidity": (0, 100)}
FIELD_FRESHNESS_S = 30
LOG = logging.getLogger("qingping_ble_collector")


def decode_payload(payload: bytes) -> dict[str, float | int] | None:
    """Decode verified FDCD service data; invalid/truncated frames return None."""
    if len(payload) < 8 or payload[1] not in (0x0E, 0x24):
        return None
    out: dict[str, float | int] = {}
    offset = 8
    while offset < len(payload):
        if offset + 2 > len(payload):
            return None
        kind, size = payload[offset], payload[offset + 1]
        offset += 2
        if offset + size > len(payload):
            return None
        part = payload[offset:offset + size]
        offset += size
        if kind == 0x01 and size == 4:
            temp, humidity = struct.unpack("<hH", part)
            out.update(temperature=temp / 10.0, humidity=humidity / 10.0)
        elif kind == 0x12 and size == 4:
            pm25, pm10 = struct.unpack("<HH", part)
            out.update(pm25=pm25, pm10=pm10)
        elif kind == 0x13 and size == 2:
            (co2,) = struct.unpack("<H", part)
            out["co2"] = co2
    if not out or any(not LIMITS[k][0] <= v <= LIMITS[k][1] for k, v in out.items()):
        return None
    return out


def address_slug(address: str) -> str:
    return address.lower().replace(":", "")


def iso_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def refresh_queued_state(payload_text: str, queued_at: float, now: float,
                         freshness_s: float = FIELD_FRESHNESS_S) -> str | None:
    """Age queued field ages at send time and discard any state that went stale."""
    try:
        payload = json.loads(payload_text)
        if payload.get("status") != "available" or not all(key in payload.get("values", {})
                                                            for key in FIELDS):
            return None
        elapsed = max(0.0, now - queued_at)
        ages = payload.get("field_age_seconds", {})
        updated_ages = {}
        for key in FIELDS:
            age = ages.get(key)
            if not isinstance(age, (int, float)) or age + elapsed > freshness_s:
                return None
            updated_ages[key] = round(age + elapsed, 2)
        payload["field_age_seconds"] = updated_ages
        return json.dumps(payload, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, AttributeError):
        return None


class RawDiagnosticWriter:
    """Opt-in, allowlisted, time-bounded and size-bounded raw FDCD capture."""

    def __init__(self, root: str | Path, duration_s: int,
                 max_bytes: int = DIAGNOSTICS_BUDGET):
        self.directory = Path(root).expanduser().resolve() / "diagnostics"
        self.duration_s = duration_s
        self.max_bytes = max_bytes
        self.started_mono = time.monotonic()
        self.deadline = self.started_mono + duration_s
        self.enabled = duration_s > 0
        self.chunk_bytes = max(1, max_bytes // 4)
        self.path: Path | None = None
        if self.enabled:
            try:
                self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.chmod(self.directory, 0o700)
                self._cleanup_old()
                self.path = self.directory / f"qingping-{int(time.time())}-{os.getpid()}.jsonl"
                self.path.touch(mode=0o600, exist_ok=True)
                os.chmod(self.path, 0o600)
            except OSError as exc:
                self.enabled = False
                self.path = None
                LOG.warning("Raw diagnostic capture disabled (%s)", type(exc).__name__)

    def _owned_files(self) -> list[Path]:
        return sorted(self.directory.glob("qingping-*.jsonl*"),
                      key=lambda path: path.stat().st_mtime if path.exists() else 0)

    def _cleanup_old(self) -> None:
        files = self._owned_files()
        # Optional diagnostics are the first data removed under pressure.
        for path in files:
            try:
                if time.time() - path.stat().st_mtime > 7 * 24 * 60 * 60:
                    path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                LOG.warning("Could not remove old raw diagnostic file (%s)",
                            type(exc).__name__)

    def _make_room(self, additional: int) -> bool:
        files = self._owned_files()
        size = sum(path.stat().st_size for path in files)
        for path in files:
            if size + additional <= self.max_bytes:
                break
            if path == self.path:
                continue
            try:
                size -= path.stat().st_size
                path.unlink()
            except FileNotFoundError:
                pass
        return size + additional <= self.max_bytes

    def disable(self) -> None:
        self.enabled = False
        try:
            files = self._owned_files()
            size = sum(path.stat().st_size for path in files)
            for path in files:
                if size <= self.max_bytes:
                    break
                try:
                    size -= path.stat().st_size
                    path.unlink()
                except FileNotFoundError:
                    pass
        except OSError as exc:
            LOG.warning("Could not rotate raw diagnostics during storage pressure (%s)",
                        type(exc).__name__)

    def write(self, address: str, payload: bytes, rssi: int | None,
              values: dict[str, Any], timestamp: str) -> None:
        if not self.enabled or not self.path:
            return
        if time.monotonic() >= self.deadline:
            self.enabled = False
            return
        record = {"received_at": timestamp, "address": address,
                  "rssi_dbm": rssi, "service_uuid": FDCD_UUID,
                  "service_data_hex": payload.hex(), "values": values}
        encoded = (json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n").encode()
        try:
            self._cleanup_old()
            if self.path.stat().st_size + len(encoded) > self.chunk_bytes:
                for index in (3, 2, 1):
                    old = self.path.with_name(f"{self.path.name}.{index}")
                    if index == 3:
                        old.unlink(missing_ok=True)
                    else:
                        newer = self.path.with_name(f"{self.path.name}.{index + 1}")
                        if old.exists():
                            old.replace(newer)
                self.path.replace(self.path.with_name(self.path.name + ".1"))
                self.path.touch(mode=0o600)
            if not self._make_room(len(encoded)):
                self.enabled = False
                LOG.warning("Raw diagnostic limit reached; raw capture disabled")
                return
            with self.path.open("ab") as stream:
                stream.write(encoded)
        except OSError as exc:
            self.enabled = False
            LOG.warning("Raw diagnostic capture disabled (%s); live BLE continues",
                        type(exc).__name__)


class DeviceState:
    def __init__(self, address: str):
        self.address = address
        self.metrics: dict[str, float | int] = {}
        self.field_received_mono: dict[str, float] = {}
        self.field_received_epoch: dict[str, float] = {}
        self.last_value_change_mono: dict[str, float] = {}
        self.last_valid_packet_mono: float | None = None
        self.last_valid_packet_utc: str | None = None
        self.rssi_dbm: int | None = None
        self.rssi_counts: dict[int, int] = {}
        self.callback_events = 0
        self.packets = 0
        self.value_changes = 0
        self.bad_packets = 0
        self.max_gap_s = 0.0
        self.gap_histogram = [0] * 36002
        self.gap_count = 0
        self.gaps_over_10_s = 0
        self.gaps_over_30_s = 0
        self.gaps_over_60_s = 0
        self.gap_duration_over_10_s = 0.0
        self.gap_duration_over_30_s = 0.0
        self.gap_duration_over_60_s = 0.0
        self.availability_seconds = {"available": 0.0, "stale": 0.0, "unavailable": 0.0}
        self._availability_status: str | None = None
        self._availability_last_mono: float | None = None
        self.availability_transitions = 0
        self.scanner_errors = 0
        self.scanner_recoveries = 0
        self.last_published_mono = 0.0
        self.last_availability: str | None = None
        self.last_availability_mono = 0.0
        self.dirty = False
        self.recent = deque(maxlen=120)

    def callback(self, rssi: int | None) -> None:
        self.callback_events += 1
        if rssi is not None:
            self.rssi_dbm = rssi
            self.rssi_counts[rssi] = self.rssi_counts.get(rssi, 0) + 1

    def accept(self, values: dict[str, float | int], mono: float, epoch: float,
               received_at: str, rssi_dbm: int | None) -> bool:
        if self.last_valid_packet_mono is not None:
            gap = mono - self.last_valid_packet_mono
            self.max_gap_s = max(self.max_gap_s, gap)
            self.gap_count += 1
            self.gap_histogram[min(max(0, int(gap * 10)), len(self.gap_histogram) - 1)] += 1
            self.gaps_over_10_s += int(gap > 10)
            self.gaps_over_30_s += int(gap > 30)
            self.gaps_over_60_s += int(gap > 60)
            self.gap_duration_over_10_s += gap if gap > 10 else 0
            self.gap_duration_over_30_s += gap if gap > 30 else 0
            self.gap_duration_over_60_s += gap if gap > 60 else 0
        changed_metrics = [key for key, value in values.items()
                           if self.metrics.get(key) != value]
        for key in changed_metrics:
            self.last_value_change_mono[key] = mono
        self.value_changes += int(bool(changed_metrics))
        self.packets += 1
        self.metrics.update(values)
        for key in values:
            self.field_received_mono[key] = mono
            self.field_received_epoch[key] = epoch
        self.last_valid_packet_mono = mono
        self.last_valid_packet_utc = received_at
        if rssi_dbm is not None:
            self.rssi_dbm = rssi_dbm
        self.dirty |= bool(changed_metrics)
        self.recent.append((mono, dict(values), rssi_dbm))
        return bool(changed_metrics)

    def freshness(self, now: float) -> tuple[str, dict[str, float], dict[str, Any]]:
        ages = {name: round(now - stamp, 2)
                for name, stamp in self.field_received_mono.items()}
        fresh = {key: value for key, value in self.metrics.items()
                 if ages.get(key, FIELD_FRESHNESS_S + 1) <= FIELD_FRESHNESS_S}
        if not self.metrics:
            status = "unavailable"
        elif all(key in fresh for key in FIELDS):
            status = "available"
        else:
            status = "stale"
        return status, ages, fresh

    def track_availability(self, now: float) -> dict[str, Any]:
        status, _, _ = self.freshness(now)
        if self._availability_last_mono is None:
            self._availability_last_mono = now
            self._availability_status = status
        else:
            if status != self._availability_status:
                transition_at = now
                if status == "stale" and self._availability_status == "available":
                    transition_at = min(
                        now, min(self.field_received_mono.values()) + FIELD_FRESHNESS_S)
                elif status == "available" and self._availability_status != "available":
                    transition_at = min(now, max(self.field_received_mono.values()))
                transition_at = max(self._availability_last_mono, transition_at)
                self.availability_seconds[self._availability_status] += max(
                    0.0, transition_at - self._availability_last_mono)
                self.availability_seconds[status] += max(0.0, now - transition_at)
                self.availability_transitions += 1
                self._availability_status = status
            else:
                self.availability_seconds[status] += max(
                    0.0, now - self._availability_last_mono)
            self._availability_last_mono = now
        total = sum(self.availability_seconds.values())
        return {"tracked_seconds": round(total, 2),
                "available_seconds": round(self.availability_seconds["available"], 2),
                "stale_seconds": round(self.availability_seconds["stale"], 2),
                "unavailable_seconds": round(self.availability_seconds["unavailable"], 2),
                "available_percent": round(100 * self.availability_seconds["available"] / total, 3)
                if total else 0.0,
                "transitions": self.availability_transitions}

    def gap_summary(self) -> dict[str, float | int | None]:
        def percentile(fraction: float) -> float | None:
            if not self.gap_count:
                return None
            target = max(1, int((self.gap_count * fraction) + 0.999999))
            seen = 0
            for index, count in enumerate(self.gap_histogram):
                seen += count
                if seen >= target:
                    return round(index / 10, 1)
            return round(self.max_gap_s, 1)

        return {"count": self.gap_count,
                "median_seconds": percentile(0.5),
                "p95_seconds": percentile(0.95),
                "max_seconds": round(self.max_gap_s, 2),
                "over_10_seconds": self.gaps_over_10_s,
                "over_10_total_duration_seconds": round(self.gap_duration_over_10_s, 2),
                "over_30_seconds": self.gaps_over_30_s,
                "over_30_total_duration_seconds": round(self.gap_duration_over_30_s, 2),
                "over_60_seconds": self.gaps_over_60_s,
                "over_60_total_duration_seconds": round(self.gap_duration_over_60_s, 2)}

    def snapshot(self, now: float) -> dict[str, Any]:
        status, ages, fresh = self.freshness(now)
        return {"device": address_slug(self.address), "room": "unknown",
                "last_valid_packet_utc": self.last_valid_packet_utc,
                "source_timestamp_utc": None,
                "values": fresh, "field_age_seconds": ages,
                "last_value_change_seconds": {
                    key: round(now - stamp, 2)
                    for key, stamp in self.last_value_change_mono.items()},
                "rssi_dbm": self.rssi_dbm, "status": status,
                "available": status == "available"}

    def should_publish(self, now: float, min_interval_s: float = 8.0,
                       heartbeat_s: float = 60.0) -> bool:
        if not all(key in self.metrics for key in FIELDS):
            return False
        status, _, _ = self.freshness(now)
        if status != "available" or now - self.last_published_mono < min_interval_s:
            return False
        return self.dirty or now - self.last_published_mono >= heartbeat_s


class Collector:
    def __init__(self, addresses: tuple[str, ...], diagnostics: RawDiagnosticWriter | None,
                 mqtt: "ShadowMQTT | None" = None, history: HistoryStore | None = None):
        self.addresses = {addr.upper() for addr in addresses}
        self.states = {addr: DeviceState(addr) for addr in sorted(self.addresses)}
        self.diagnostics = diagnostics
        self.mqtt = mqtt
        self.history = history
        self.total_packets = 0
        self.bad_packets = 0
        self.dropped_callback = 0
        self.scanner_restarts = 0
        self.started_mono = time.monotonic()

    def note_callback(self, address: str, rssi: int | None) -> None:
        state = self.states.get(address.upper())
        if state:
            state.callback(rssi)

    def receive(self, address: str, payload: bytes, rssi: int | None,
                now: float | None = None, epoch: float | None = None,
                timestamp: str | None = None) -> bool:
        address = address.upper()
        if address not in self.addresses:
            return False
        values = decode_payload(payload)
        if values is None:
            self.bad_packets += 1
            self.states[address].bad_packets += 1
            return False
        now = time.monotonic() if now is None else now
        epoch = time.time() if epoch is None else epoch
        timestamp = iso_utc() if timestamp is None else timestamp
        state = self.states[address]
        changed = state.accept(values, now, epoch, timestamp, rssi)
        self.total_packets += 1
        state_id = address_slug(address)
        if self.history:
            self.history.observe(state_id, values, now, epoch)
        if self.diagnostics:
            self.diagnostics.write(address, payload, rssi, values, timestamp)
        return changed

    def note_scanner_error(self) -> None:
        self.scanner_restarts += 1
        for state in self.states.values():
            state.scanner_errors += 1

    def note_scanner_recovery(self) -> None:
        for state in self.states.values():
            state.scanner_recoveries += 1

    def flush(self, now: float | None = None, heartbeat_s: float = 60.0) -> None:
        now = time.monotonic() if now is None else now
        for state in self.states.values():
            state.track_availability(now)
            snapshot = state.snapshot(now)
            availability_changed = snapshot["status"] != state.last_availability
            if self.mqtt and (availability_changed or
                              now - state.last_availability_mono >= 60):
                if self.mqtt.set_device_availability(state, snapshot["status"]):
                    state.last_availability = snapshot["status"]
                    state.last_availability_mono = now
                    if availability_changed and snapshot["status"] == "available":
                        state.dirty = True
            if not state.should_publish(now, heartbeat_s=heartbeat_s):
                continue
            if self.mqtt is not None and not self.mqtt.send(state, snapshot):
                continue
            state.last_published_mono = now
            state.dirty = False

    def storage_tick(self, mono: float | None = None, epoch: float | None = None) -> None:
        if self.history:
            self.history.tick(self.states, time.monotonic() if mono is None else mono,
                              time.time() if epoch is None else epoch)
            if self.history.storage_pressure:
                if self.diagnostics:
                    self.diagnostics.disable()
                self.history.remove_optional_diagnostics()
                self.history.storage_pressure = False

    def summary(self, now: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now is None else now
        elapsed = max(0.001, now - self.started_mono)
        devices = {}
        for address, state in self.states.items():
            status, ages, _ = state.freshness(now)
            ordered_rssi = sorted(state.rssi_counts.items())
            rssi_total = sum(count for _, count in ordered_rssi)
            median_rank = (rssi_total - 1) // 2
            seen = 0
            median_rssi = None
            for value, count in ordered_rssi:
                seen += count
                if seen > median_rank:
                    median_rssi = value
                    break
            devices[address] = {
                "room": "unknown", "callback_events": state.callback_events,
                "valid_packets": state.packets,
                "callback_events_per_second": round(state.callback_events / elapsed, 3),
                "valid_packets_per_second": round(state.packets / elapsed, 3),
                "value_changes": state.value_changes, "bad_packets": state.bad_packets,
                "last_valid_packet_utc": state.last_valid_packet_utc,
                "fresh_fields": sorted(state.freshness(now)[2]),
                "last_value_change_seconds": {
                    key: round(now - stamp, 2)
                    for key, stamp in state.last_value_change_mono.items()},
                "field_age_seconds": ages, "status": status,
                "rssi_dbm": state.rssi_dbm, "max_gap_seconds": round(state.max_gap_s, 2),
                "rssi_min_dbm": min(state.rssi_counts) if state.rssi_counts else None,
                "rssi_median_dbm": median_rssi,
                "rssi_max_dbm": max(state.rssi_counts) if state.rssi_counts else None,
                "gap_statistics": state.gap_summary(),
                "availability": state.track_availability(now),
                "gaps_over_10_seconds": state.gaps_over_10_s,
                "gaps_over_30_seconds": state.gaps_over_30_s,
                "gaps_over_60_seconds": state.gaps_over_60_s,
                "scanner_errors": state.scanner_errors,
                "scanner_recoveries": state.scanner_recoveries,
            }
        process_usage = resource.getrusage(resource.RUSAGE_SELF)
        try:
            resident_pages = int(Path("/proc/self/statm").read_text().split()[1])
            current_rss_bytes = resident_pages * os.sysconf("SC_PAGE_SIZE")
        except (OSError, IndexError, ValueError):
            current_rss_bytes = None
        return {"target_devices": len(self.states), "elapsed_seconds": round(elapsed, 1),
                "valid_packets": self.total_packets, "invalid_fdcd_packets": self.bad_packets,
                "dropped_callbacks": self.dropped_callback,
                "scanner_restarts": self.scanner_restarts, "devices": devices,
                "process_cpu_average_percent": round(
                    100 * (process_usage.ru_utime + process_usage.ru_stime) / elapsed, 3),
                "process_rss_current_bytes": current_rss_bytes,
                "process_rss_peak_kib": int(process_usage.ru_maxrss),
                "history_bytes": self.history.file_bytes() if self.history else 0,
                "history_status": ("paused" if self.history and self.history.history_paused
                                   else "available" if self.history else "disabled"),
                "history_pause_reason": self.history.pause_reason if self.history else None,
                "history_recovery_attempts": (self.history.recovery_attempts
                                               if self.history else 0),
                "history_recovery_failures": (self.history.recovery_failures
                                               if self.history else 0),
                "history_pending_aggregates": (len(self.history._pending_aggregates)
                                               if self.history else 0),
                "total_data_bytes": self.history.total_bytes() if self.history else 0,
                "outbox_bytes": self.mqtt.outbox.file_bytes() if self.mqtt else 0}


class ShadowMQTT:
    """TLS-only, QoS 1 Shadow publisher with a durable latest-state outbox."""

    def __init__(self, host: str, port: int, client_id: str, ca_file: str | None,
                 prefix: str, outbox: DurableOutbox):
        try:
            import paho.mqtt.client as mqtt
        except ImportError as exc:
            raise RuntimeError("Install paho-mqtt in the isolated virtual environment") from exc
        self.mqtt = mqtt
        self.outbox = outbox
        self.prefix = prefix.strip("/")
        if not re.fullmatch(r"[a-zA-Z0-9/_-]+", self.prefix) or "shadow" not in self.prefix.split("/"):
            raise ValueError("MQTT prefix must be a safe dedicated Shadow topic")
        self.connected = threading.Event()
        self.stopping = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                                  protocol=mqtt.MQTTv311)
        ctx = ssl.create_default_context(cafile=ca_file)
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        self.client.tls_set_context(ctx)
        user = os.environ.get("QINGPING_MQTT_USER")
        password = os.environ.get("QINGPING_MQTT_PASSWORD")
        if not user or not password:
            raise RuntimeError("MQTT username and password are required")
        if user:
            self.client.username_pw_set(user, password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.will_set(f"{self.prefix}/collector/availability", "offline", qos=1, retain=True)
        self.client.connect_async(host, port, keepalive=30)
        self.client.loop_start()
        self.worker = threading.Thread(target=self._publish_loop,
                                       name="qingping-mqtt-outbox", daemon=True)
        self.worker.start()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if not reason_code.is_failure:
            self.connected.set()
            self.set_collector_availability("online")
            LOG.info("MQTT TLS connected; QoS 1 delivery awaiting PUBACK")
        else:
            self.connected.clear()
            LOG.warning("MQTT connection refused: %s", reason_code)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        self.connected.clear()
        LOG.warning("MQTT disconnected: %s", reason_code)

    def set_collector_availability(self, status: str) -> bool:
        return self.outbox.enqueue(f"{self.prefix}/collector/availability", status)

    def set_device_availability(self, state: DeviceState, status: str) -> bool:
        availability = "online" if status == "available" else "offline"
        topic = f"{self.prefix}/{address_slug(state.address)}/availability"
        return self.outbox.enqueue(topic, availability)

    def send(self, state: DeviceState, payload: dict[str, Any]) -> bool:
        topic = f"{self.prefix}/{address_slug(state.address)}/state"
        encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False)
        return self.outbox.enqueue(topic, encoded)

    def _publish_loop(self) -> None:
        while not self.stopping.is_set():
            if not self.connected.wait(timeout=0.5):
                continue
            item = self.outbox.next_due()
            if not item:
                self.stopping.wait(0.25)
                continue
            try:
                payload = item["payload"]
                if item["topic"].endswith("/state"):
                    payload = refresh_queued_state(payload, item["updated"], time.time())
                    if payload is None:
                        self.outbox.acknowledge(item)
                        continue
                info = self.client.publish(item["topic"], payload, qos=1,
                                           retain=item["topic"].endswith("/availability"))
                if info.rc == self.mqtt.MQTT_ERR_SUCCESS:
                    info.wait_for_publish(timeout=5)
                    if info.is_published():
                        self.outbox.acknowledge(item)
                        continue
            except Exception as exc:
                LOG.warning("MQTT delivery failed (%s)", type(exc).__name__)
            self.outbox.failed(item)
            if item["attempts"] + 1 >= self.outbox.max_attempts:
                LOG.warning("MQTT update reached bounded retry limit; next fresh state can replace it")

    def stop(self, states=()) -> None:
        self.stopping.set()
        self.worker.join(timeout=6)
        try:
            if self.connected.is_set():
                topics = [f"{self.prefix}/{address_slug(state.address)}/availability"
                          for state in states]
                topics.append(f"{self.prefix}/collector/availability")
                for topic in topics:
                    try:
                        info = self.client.publish(topic, "offline", qos=1, retain=True)
                        info.wait_for_publish(timeout=5)
                    except Exception as exc:
                        LOG.warning("Could not confirm offline availability (%s)", type(exc).__name__)
            else:
                for state in states:
                    self.set_device_availability(state, "unavailable")
                self.set_collector_availability("offline")
            self.client.disconnect()
            self.client.loop_stop()
        finally:
            self.outbox.close()


async def scan_forever(collector: Collector, adapter: str, seconds: int,
                       report_interval: int = 60) -> None:
    try:
        from bleak import BleakScanner
    except ImportError as exc:
        raise RuntimeError("Install bleak in a private venv: pip install bleak") from exc
    deadline = time.monotonic() + seconds if seconds else None
    start = time.monotonic()
    backoff = 2
    had_error = False
    next_heartbeat = start + 60
    next_report = start + report_interval
    try:
        while deadline is None or time.monotonic() < deadline:
            def callback(device, advertisement):
                address = device.address.upper()
                if address not in collector.addresses:
                    return
                collector.note_callback(address, advertisement.rssi)
                payload = advertisement.service_data.get(FDCD_UUID)
                if payload is None:
                    return
                try:
                    collector.receive(address, payload, advertisement.rssi)
                except Exception:
                    collector.dropped_callback += 1
                    LOG.exception("BLE callback processing failed")

            try:
                scanner = BleakScanner(callback, scanning_mode="active",
                                       bluez={"adapter": adapter})
                async with scanner:
                    if had_error:
                        collector.note_scanner_recovery()
                        had_error = False
                    LOG.info("Active BLE scan started on %s (no pairing/GATT)", adapter)
                    backoff = 2
                    while deadline is None or time.monotonic() < deadline:
                        await asyncio.sleep(1)
                        collector.flush()
                        collector.storage_tick()
                        now = time.monotonic()
                        if collector.mqtt and now >= next_heartbeat:
                            collector.mqtt.set_collector_availability("online")
                            next_heartbeat = now + 60
                        if time.monotonic() >= next_report:
                            LOG.info("collector health %s", json.dumps(collector.summary()))
                            next_report = time.monotonic() + report_interval
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                collector.note_scanner_error()
                had_error = True
                LOG.warning("Scanner failed (%s); retry in %ss", type(exc).__name__, backoff)
                wait = min(backoff, max(0, deadline - time.monotonic())) if deadline else backoff
                retry_at = time.monotonic() + wait
                while time.monotonic() < retry_at:
                    await asyncio.sleep(min(1.0, retry_at - time.monotonic()))
                    collector.flush()
                    collector.storage_tick()
                    now = time.monotonic()
                    if collector.mqtt and now >= next_heartbeat:
                        collector.mqtt.set_collector_availability("online")
                        next_heartbeat = now + 60
                    if now >= next_report:
                        LOG.info("collector health %s", json.dumps(collector.summary()))
                        next_report = now + report_interval
                backoff = min(backoff * 2, 60)
    finally:
        collector.storage_tick()
        LOG.info("FINAL SUMMARY %s", json.dumps(collector.summary()))
        LOG.info("Elapsed %.1fs", time.monotonic() - start)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", default="hci0")
    parser.add_argument("--seconds", type=int, default=300,
                        help="Bounded duration; 0 means continuous until manually stopped")
    parser.add_argument("--device", action="append", default=[], help="Allowlisted BLE MAC")
    parser.add_argument("--data-dir", default="~/.local/share/airquality-qingping",
                        help="Local runtime directory for SQLite, diagnostics and outbox")
    parser.add_argument("--log-file", help="Optional private rotating log file (1 MiB x 3 files)")
    parser.add_argument("--raw-diagnostics-seconds", type=int, default=0,
                        help="Opt-in target-only raw diagnostics, maximum 900 seconds")
    parser.add_argument("--replay-jsonl", help="Offline verification of a captured raw JSONL file")
    parser.add_argument("--publish-mqtt", action="store_true",
                        help="Explicitly enable TLS MQTT Shadow delivery")
    parser.add_argument("--mqtt-host", help="TLS broker hostname")
    parser.add_argument("--mqtt-port", type=int, default=8883)
    parser.add_argument("--mqtt-ca-file", help="CA certificate (optional for public CA)")
    parser.add_argument("--mqtt-topic-prefix", default="air-automation/shadow/qingping")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    if args.replay_jsonl and (args.publish_mqtt or args.mqtt_host or args.raw_diagnostics_seconds):
        parser.error("offline replay cannot write diagnostics or publish MQTT")
    if args.seconds < 0:
        parser.error("--seconds must be nonnegative")
    if not 0 <= args.raw_diagnostics_seconds <= 900:
        parser.error("--raw-diagnostics-seconds must be in 1..900 when enabled")
    if args.publish_mqtt and not args.mqtt_host:
        parser.error("--publish-mqtt requires --mqtt-host; no broker is provisioned automatically")
    if args.mqtt_host and not args.publish_mqtt:
        parser.error("--mqtt-host requires explicit --publish-mqtt")
    addresses = args.device
    if not addresses:
        parser.error("explicit --device allowlist required")
    if len({a.upper() for a in addresses}) != len(addresses) or any(
            not re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", address)
            for address in addresses):
        parser.error("--device values must be unique valid BLE addresses")
    return args, tuple(address.upper() for address in addresses)


def replay_jsonl(collector: Collector, path: str) -> dict[str, Any]:
    """Validate captured, allowlisted FDCD frames without BLE or MQTT activity."""
    from datetime import datetime
    start_utc = None
    end_mono = 0.0
    decoded: dict[str, int] = {}
    with Path(path).open(encoding="utf-8") as source:
        for row in source:
            item = json.loads(row)
            raw = item.get("service_data_hex")
            if raw is None:
                continue
            moment = datetime.fromisoformat(item["received_at"])
            if start_utc is None:
                start_utc = moment
            end_mono = (moment - start_utc).total_seconds() + 1.0
            if collector.receive(item["address"], bytes.fromhex(raw),
                                 item.get("rssi_dbm"), now=end_mono,
                                 epoch=moment.timestamp(), timestamp=item["received_at"]):
                address = item["address"].upper()
                decoded[address] = decoded.get(address, 0) + 1
    summary = collector.summary(end_mono)
    summary["changed_payload_events"] = decoded
    return summary


async def main(argv=None) -> int:
    args, addresses = parse_args(argv)
    loop = asyncio.get_running_loop()
    current = asyncio.current_task()
    if current:
        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(signum, current.cancel)
            except (NotImplementedError, RuntimeError):
                pass
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log_file:
        log_path = Path(args.log_file).expanduser()
        log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(log_path.parent, 0o700)
        file_handler = RotatingFileHandler(log_path, maxBytes=1024 * 1024,
                                           backupCount=2, encoding="utf-8")
        os.chmod(log_path, 0o600)
        handlers.append(file_handler)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers, force=True)
    if args.replay_jsonl:
        collector = Collector(addresses, None)
        print(json.dumps(replay_jsonl(collector, args.replay_jsonl), indent=2))
        return 0
    data_dir = Path(args.data_dir).expanduser()
    history = HistoryStore(data_dir)
    diagnostics = None
    mqtt = None
    outbox = None
    collector = None
    try:
        diagnostics = (RawDiagnosticWriter(data_dir, args.raw_diagnostics_seconds)
                       if args.raw_diagnostics_seconds else None)
        if args.publish_mqtt:
            outbox = DurableOutbox(data_dir)
            mqtt = ShadowMQTT(args.mqtt_host, args.mqtt_port, "air-qingping-shadow",
                              args.mqtt_ca_file, args.mqtt_topic_prefix, outbox)
        collector = Collector(addresses, diagnostics, mqtt, history)
        LOG.info("Targets: %s; local history: %s", len(addresses), data_dir)
        await scan_forever(collector, args.adapter, args.seconds)
    except asyncio.CancelledError:
        LOG.info("Shutdown requested; scanner and storage are closing")
    finally:
        if mqtt:
            mqtt.stop(collector.states.values() if collector else ())
        elif outbox:
            outbox.close()
        history.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        raise SystemExit(130)
