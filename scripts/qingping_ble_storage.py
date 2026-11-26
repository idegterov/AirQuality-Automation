"""Bounded, local-only SQLite history and latest-state MQTT outbox."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import errno
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
from typing import Any

SNAPSHOT_PERIOD_S = 30
AGGREGATE_PERIOD_S = 300
SNAPSHOT_RETENTION_S = 48 * 60 * 60
AGGREGATE_RETENTION_S = 30 * 24 * 60 * 60
FIELD_FRESHNESS_S = 30
HISTORY_BUDGET = 32 * 1024 * 1024
OUTBOX_BUDGET = 5 * 1024 * 1024
TOTAL_BUDGET = 50 * 1024 * 1024
DIAGNOSTICS_BUDGET = 10 * 1024 * 1024
FREE_DISK_RESERVE = 64 * 1024 * 1024
WRITE_HEADROOM = 64 * 1024
RECOVERY_MAX_ATTEMPTS = 5
RECOVERY_BACKOFF_BASE_S = 1.0
RECOVERY_BACKOFF_MAX_S = 60.0
RECOVERY_COOLDOWN_S = 300.0
METRICS = ("pm25", "pm10", "co2", "temperature", "humidity")
LOG = logging.getLogger("qingping_ble_storage")


class StorageLimitError(Exception):
    """The collector's own byte budget has been reached."""


class DiskPressureError(Exception):
    """The filesystem does not have the configured free-space reserve."""


class FatalStorageError(Exception):
    """The existing database is unsafe to modify or cannot be opened safely."""


def iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class MetricWindow:
    area: float = 0.0
    coverage_s: float = 0.0
    minimum: float | int | None = None
    maximum: float | int | None = None
    last: float | int | None = None
    last_observed_epoch: float | None = None
    observation_count: int = 0

    def observe(self, value: float | int, epoch: float, count: bool) -> None:
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)
        self.last = value
        self.last_observed_epoch = epoch
        if count:
            self.observation_count += 1

    def add(self, value: float | int, duration: float, observed_epoch: float) -> None:
        if duration <= 0:
            return
        self.area += float(value) * duration
        self.coverage_s += duration
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)
        self.last = value
        if self.last_observed_epoch is None or observed_epoch > self.last_observed_epoch:
            self.last_observed_epoch = observed_epoch

    def result(self, bucket_end: float) -> dict[str, Any]:
        return {
            "average": round(self.area / self.coverage_s, 3) if self.coverage_s else None,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "last": self.last,
            # Equal consecutive BLE payload values count once per value run per bucket.
            # This is a distinct-value count, not a count of independent sensor samples.
            "valid_observation_count": self.observation_count,
            "coverage_seconds": round(self.coverage_s, 3),
            "age_seconds": (round(max(0.0, bucket_end - self.last_observed_epoch), 3)
                            if self.last_observed_epoch is not None else None),
        }


@dataclass
class _FieldClock:
    value: float | int
    last_mono: float
    last_epoch: float
    integrated_until: float
    observation_bucket: int


class TemporalAggregator:
    """Time-weight values between callbacks; repeated payloads do not inflate counts."""

    def __init__(self, interval_s: int = AGGREGATE_PERIOD_S,
                 freshness_s: int = FIELD_FRESHNESS_S):
        self.interval_s = interval_s
        self.freshness_s = freshness_s
        self.fields: dict[tuple[str, str], _FieldClock] = {}
        self.windows: dict[tuple[str, int, str], MetricWindow] = {}

    def _window(self, device: str, bucket: int, metric: str) -> MetricWindow:
        key = (device, bucket, metric)
        if key not in self.windows:
            self.windows[key] = MetricWindow()
        return self.windows[key]

    def _integrate(self, device: str, metric: str, state: _FieldClock,
                   end_mono: float) -> None:
        end = min(end_mono, state.last_mono + self.freshness_s)
        cursor = state.integrated_until
        offset = state.last_epoch - state.last_mono
        while cursor < end:
            wall = cursor + offset
            bucket = int(wall // self.interval_s) * self.interval_s
            boundary_mono = bucket + self.interval_s - offset
            segment_end = min(end, boundary_mono)
            if segment_end <= cursor:
                break
            self._window(device, bucket, metric).add(
                state.value, segment_end - cursor, state.last_epoch)
            cursor = segment_end
        state.integrated_until = max(state.integrated_until, end)

    def observe(self, device: str, values: dict[str, float | int],
                mono: float, epoch: float) -> None:
        bucket = int(epoch // self.interval_s) * self.interval_s
        for metric, value in values.items():
            key = (device, metric)
            previous = self.fields.get(key)
            if previous:
                self._integrate(device, metric, previous, mono)
            changed = previous is None or previous.value != value
            new_bucket = previous is None or previous.observation_bucket != bucket
            self._window(device, bucket, metric).observe(value, epoch, changed or new_bucket)
            self.fields[key] = _FieldClock(value, mono, epoch, mono, bucket)

    def tick(self, mono: float, epoch: float) -> list[tuple[str, int, dict[str, dict[str, Any]]]]:
        for (device, metric), state in self.fields.items():
            self._integrate(device, metric, state, mono)
        ready_buckets = sorted({bucket for _, bucket, _ in self.windows
                                if bucket + self.interval_s <= epoch})
        result: list[tuple[str, int, dict[str, dict[str, Any]]]] = []
        for bucket in ready_buckets:
            devices = sorted({device for device, b, _ in self.windows if b == bucket})
            for device in devices:
                metrics = {metric: window.result(bucket + self.interval_s)
                           for (d, b, metric), window in list(self.windows.items())
                           if d == device and b == bucket}
                result.append((device, bucket, metrics))
            for key in [key for key in self.windows if key[1] == bucket]:
                del self.windows[key]
        return result


class HistoryStore:
    """Periodic telemetry only. No method is called per raw packet for disk I/O."""

    def __init__(self, root: str | Path, max_bytes: int = HISTORY_BUDGET,
                 total_bytes: int = TOTAL_BUDGET):
        self.root = Path(root).expanduser().resolve()
        self.path = self.root / "telemetry.sqlite3"
        self.max_bytes = max_bytes
        self.total_bytes_cap = total_bytes
        self.aggregator = TemporalAggregator()
        self.history_paused = False
        self.storage_pressure = False
        self._last_maintenance = 0.0
        self.conn: sqlite3.Connection | None = None
        self.pause_reason: str | None = None
        self.recovery_attempts = 0
        self.recovery_failures = 0
        self._recovery_attempts_in_cycle = 0
        self._next_recovery_mono = 0.0
        self._recovery_disabled = False
        self._pending_aggregates: deque[tuple[str, int, dict[str, dict[str, Any]]]] = deque()
        self._pending_aggregate_limit = 24
        self.pending_aggregate_drops = 0
        try:
            self._open_connection()
        except (OSError, sqlite3.Error, FatalStorageError, DiskPressureError,
                StorageLimitError) as exc:
            self._pause(self._classify_error(exc), exc)

    @staticmethod
    def _schema_sql() -> str:
        return """
            CREATE TABLE IF NOT EXISTS snapshots (
                device TEXT NOT NULL, slot INTEGER NOT NULL, timestamp_utc TEXT NOT NULL,
                room TEXT NOT NULL DEFAULT 'unknown', pm25 REAL, pm10 REAL, co2 REAL,
                temperature REAL, humidity REAL, status TEXT NOT NULL,
                field_age_json TEXT NOT NULL, rssi_dbm INTEGER,
                PRIMARY KEY(device, slot)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS aggregates (
                device TEXT NOT NULL, bucket INTEGER NOT NULL, timestamp_utc TEXT NOT NULL,
                metric_json TEXT NOT NULL, PRIMARY KEY(device, bucket)
            ) WITHOUT ROWID;
        """

    def _open_connection(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        if shutil.disk_usage(self.root).free < FREE_DISK_RESERVE:
            raise DiskPressureError("free-space reserve is below 64 MiB")

        existed = self.path.exists() and self.path.stat().st_size > 0
        conn = sqlite3.connect(self.path, timeout=2)
        try:
            if existed:
                check = conn.execute("PRAGMA quick_check").fetchall()
                if check != [("ok",)]:
                    raise FatalStorageError("SQLite quick_check did not return ok")
                tables = {row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                if tables and tables != {"snapshots", "aggregates"}:
                    raise FatalStorageError("database schema is not owned by this collector")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=2000")
            conn.execute("PRAGMA journal_size_limit=4194304")
            conn.execute("PRAGMA wal_autocheckpoint=256")
            page_size = conn.execute("PRAGMA page_size").fetchone()[0]
            reserved = 4 * 1024 * 1024 + 64 * 1024
            page_limit = max(1, (self.max_bytes - reserved) // page_size)
            conn.execute(f"PRAGMA max_page_count={page_limit}")
            conn.executescript(self._schema_sql())
            conn.commit()
            os.chmod(self.path, 0o600)
            self.conn = conn
        except Exception:
            conn.close()
            raise

    def _classify_error(self, exc: BaseException) -> str:
        if isinstance(exc, (StorageLimitError,)):
            return "storage_cap"
        if isinstance(exc, (DiskPressureError,)):
            return "disk_pressure"
        if isinstance(exc, FatalStorageError):
            return "database_corruption_or_fatal"
        if isinstance(exc, OSError):
            return "disk_pressure" if exc.errno == errno.ENOSPC else "fatal_filesystem_error"
        if isinstance(exc, sqlite3.Error):
            code = getattr(exc, "sqlite_errorcode", None)
            base_code = code & 0xFF if isinstance(code, int) else None
            text = str(exc).lower()
            if base_code == sqlite3.SQLITE_FULL or "disk is full" in text or "no space" in text:
                try:
                    free = shutil.disk_usage(self.root).free
                except OSError:
                    free = 0
                return "disk_pressure" if free < FREE_DISK_RESERVE else "storage_cap"
            if any(word in text for word in ("malformed", "corrupt", "not a database")):
                return "database_corruption_or_fatal"
            if (base_code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
                              sqlite3.SQLITE_INTERRUPT) or
                    any(word in text for word in ("locked", "busy", "interrupted"))):
                return "temporary_sqlite_error"
            return "database_corruption_or_fatal"
        return "fatal_filesystem_error"

    def _pause(self, reason: str, exc: BaseException | None = None) -> None:
        was_paused = self.history_paused
        self.history_paused = True
        self.pause_reason = reason
        self.storage_pressure = reason in ("storage_cap", "disk_pressure")
        if reason in ("database_corruption_or_fatal", "fatal_filesystem_error"):
            self._recovery_disabled = True
        elif not was_paused:
            self._recovery_attempts_in_cycle = 0
            self._next_recovery_mono = time.monotonic() + RECOVERY_BACKOFF_BASE_S
        if not was_paused:
            detail = f" ({type(exc).__name__}: {exc})" if exc else ""
            LOG.warning("SQLite history paused: reason=%s%s; live BLE collection continues",
                        reason, detail)

    def _ensure_write_capacity(self) -> None:
        if self.conn is None:
            raise sqlite3.OperationalError("history database is not open")
        db_bytes = self.file_bytes()
        total_bytes = self.total_bytes()
        if self._recovery_disabled:
            raise OSError(errno.EIO, "collector storage size check failed")
        if (db_bytes + WRITE_HEADROOM > self.max_bytes or
                total_bytes + WRITE_HEADROOM > self.total_bytes_cap):
            raise StorageLimitError("collector storage budget reached")
        if shutil.disk_usage(self.root).free < FREE_DISK_RESERVE:
            raise DiskPressureError("free-space reserve is below 64 MiB")

    def _write(self, operation) -> bool:
        if self.history_paused:
            return False
        try:
            self._ensure_write_capacity()
            with self.conn:
                operation(self.conn)
            if self.file_bytes() > self.max_bytes:
                raise StorageLimitError("SQLite database, WAL and SHM exceed history budget")
            if self.total_bytes() > self.total_bytes_cap:
                raise StorageLimitError("collector data exceeds total storage budget")
            return True
        except (sqlite3.Error, OSError, DiskPressureError, StorageLimitError) as exc:
            self._pause(self._classify_error(exc), exc)
            return False

    def observe(self, device: str, values: dict[str, float | int],
                mono: float, epoch: float) -> None:
        self.aggregator.observe(device, values, mono, epoch)

    def record_snapshot(self, device: str, snapshot: dict[str, Any], epoch: float) -> bool:
        slot = int(epoch // SNAPSHOT_PERIOD_S) * SNAPSHOT_PERIOD_S
        values = snapshot["values"]
        row = (device, slot, iso_utc(epoch), "unknown",
               *(values.get(key) for key in METRICS), snapshot["status"],
               json.dumps(snapshot["field_age_seconds"], separators=(",", ":")),
               snapshot["rssi_dbm"])
        def insert(conn: sqlite3.Connection) -> None:
            conn.execute("""INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(device,slot) DO UPDATE SET timestamp_utc=excluded.timestamp_utc,
                    pm25=excluded.pm25, pm10=excluded.pm10, co2=excluded.co2,
                    temperature=excluded.temperature, humidity=excluded.humidity,
                    status=excluded.status, field_age_json=excluded.field_age_json,
                    rssi_dbm=excluded.rssi_dbm""", row)
        return self._write(insert)

    def record_aggregate(self, device: str, bucket: int,
                         metrics: dict[str, dict[str, Any]]) -> bool:
        if self.history_paused:
            self._queue_aggregate(device, bucket, metrics)
            return False
        if not self._flush_pending_aggregates():
            self._queue_aggregate(device, bucket, metrics)
            return False
        if self._persist_aggregate(device, bucket, metrics):
            return True
        self._queue_aggregate(device, bucket, metrics)
        return False

    def _persist_aggregate(self, device: str, bucket: int,
                           metrics: dict[str, dict[str, Any]]) -> bool:
        encoded = json.dumps(metrics, separators=(",", ":"), allow_nan=False)
        row = (device, bucket, iso_utc(bucket + AGGREGATE_PERIOD_S), encoded)
        return self._write(lambda conn: conn.execute(
            "INSERT OR REPLACE INTO aggregates VALUES (?,?,?,?)", row))

    def _queue_aggregate(self, device: str, bucket: int,
                         metrics: dict[str, dict[str, Any]]) -> None:
        if len(self._pending_aggregates) >= self._pending_aggregate_limit:
            self._pending_aggregates.popleft()
            self.pending_aggregate_drops += 1
            if self.pending_aggregate_drops == 1 or self.pending_aggregate_drops % 12 == 0:
                LOG.warning("Dropping oldest paused-history aggregate; total_drops=%s",
                            self.pending_aggregate_drops)
        self._pending_aggregates.append((device, bucket, metrics))

    def _flush_pending_aggregates(self) -> bool:
        while self._pending_aggregates and not self.history_paused:
            device, bucket, metrics = self._pending_aggregates[0]
            if not self._persist_aggregate(device, bucket, metrics):
                return False
            self._pending_aggregates.popleft()
        return not self.history_paused

    def tick(self, devices: dict[str, Any], mono: float, epoch: float) -> None:
        ready = self.aggregator.tick(mono, epoch)
        for device, bucket, metrics in ready:
            self.record_aggregate(device, bucket, metrics)
        slot = int(epoch // SNAPSHOT_PERIOD_S)
        if not hasattr(self, "_last_snapshot_slot") or slot > self._last_snapshot_slot:
            for address, state in devices.items():
                slug = address.lower().replace(":", "")
                self.record_snapshot(slug, state.snapshot(mono), epoch)
            self._last_snapshot_slot = slot
        if epoch - self._last_maintenance >= 300:
            self.maintenance(epoch)
        elif self.history_paused:
            self._attempt_recovery(epoch=epoch)

    def file_bytes(self) -> int:
        total = 0
        for name in ("telemetry.sqlite3", "telemetry.sqlite3-wal", "telemetry.sqlite3-shm"):
            try:
                path = self.root / name
                if path.is_file():
                    total += path.stat().st_size
            except FileNotFoundError:
                continue
            except OSError as exc:
                self._pause("fatal_filesystem_error", exc)
                break
        return total

    def total_bytes(self) -> int:
        total = 0
        for path in self.root.rglob("*"):
            try:
                if path.is_file():
                    total += path.stat().st_size
            except FileNotFoundError:
                continue
            except OSError as exc:
                self._pause("fatal_filesystem_error", exc)
                break
        return total

    def maintenance(self, epoch: float) -> None:
        self._last_maintenance = epoch
        if self.history_paused:
            if (self.conn is not None and
                    self.pause_reason in ("storage_cap", "disk_pressure")):
                try:
                    if (self.file_bytes() > self.max_bytes - WRITE_HEADROOM or
                            self.total_bytes() > self.total_bytes_cap - WRITE_HEADROOM):
                        self._checkpoint()
                    self._delete_expired(epoch)
                    self._checkpoint()
                except (sqlite3.Error, OSError) as exc:
                    self._pause(self._classify_error(exc), exc)
            self._attempt_recovery(epoch=epoch)
            return
        try:
            if self.conn is None:
                raise sqlite3.OperationalError("history database is not open")
            db_bytes = self.file_bytes()
            total_bytes = self.total_bytes()
            if self._recovery_disabled:
                raise OSError(errno.EIO, "collector storage size check failed")
            if (db_bytes > self.max_bytes - WRITE_HEADROOM or
                    total_bytes > self.total_bytes_cap - WRITE_HEADROOM):
                self._checkpoint()
            self._delete_expired(epoch)
            if shutil.disk_usage(self.root).free < FREE_DISK_RESERVE:
                raise DiskPressureError("free-space reserve is below 64 MiB")
            db_bytes = self.file_bytes()
            total_bytes = self.total_bytes()
            if self._recovery_disabled:
                raise OSError(errno.EIO, "collector storage size check failed")
            if (db_bytes > self.max_bytes * 0.8 or
                    total_bytes > self.total_bytes_cap * 0.8):
                self._checkpoint()
            db_bytes = self.file_bytes()
            total_bytes = self.total_bytes()
            if self._recovery_disabled:
                raise OSError(errno.EIO, "collector storage size check failed")
            if db_bytes > self.max_bytes:
                raise StorageLimitError("SQLite database, WAL and SHM exceed history budget")
            if total_bytes > self.total_bytes_cap:
                raise StorageLimitError("collector data exceeds total storage budget")
            if shutil.disk_usage(self.root).free < FREE_DISK_RESERVE:
                raise DiskPressureError("free-space reserve is below 64 MiB")
            self.storage_pressure = (self.file_bytes() > self.max_bytes * 0.8 or
                                     self.total_bytes() > self.total_bytes_cap * 0.8)
        except (sqlite3.Error, OSError, DiskPressureError, StorageLimitError) as exc:
            self._pause(self._classify_error(exc), exc)

    def _delete_expired(self, epoch: float) -> None:
        if self.conn is None:
            raise sqlite3.OperationalError("history database is not open")
        with self.conn:
            self.conn.execute("DELETE FROM snapshots WHERE slot < ?",
                              (epoch - SNAPSHOT_RETENTION_S,))
            self.conn.execute("DELETE FROM aggregates WHERE bucket < ?",
                              (epoch - AGGREGATE_RETENTION_S,))

    def _checkpoint(self) -> None:
        if self.conn is None:
            raise sqlite3.OperationalError("history database is not open")
        result = self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if result and result[0] != 0:
            raise sqlite3.OperationalError("SQLite checkpoint remained busy")

    def _attempt_recovery(self, epoch: float | None = None,
                          now_mono: float | None = None) -> bool:
        if not self.history_paused or self._recovery_disabled:
            return False
        now_mono = time.monotonic() if now_mono is None else now_mono
        if now_mono < self._next_recovery_mono:
            return False
        if self._recovery_attempts_in_cycle >= RECOVERY_MAX_ATTEMPTS:
            self._recovery_attempts_in_cycle = 0
            self._next_recovery_mono = now_mono + RECOVERY_COOLDOWN_S
            LOG.warning("SQLite recovery retry window exhausted after %s failures; "
                        "next bounded attempt window in %.0f seconds",
                        self.recovery_failures, RECOVERY_COOLDOWN_S)
            return False

        self._recovery_attempts_in_cycle += 1
        self.recovery_attempts += 1
        attempt = self._recovery_attempts_in_cycle
        try:
            if shutil.disk_usage(self.root).free < FREE_DISK_RESERVE:
                raise DiskPressureError("free-space reserve is below 64 MiB")
            if self.conn is not None:
                try:
                    self.conn.close()
                finally:
                    self.conn = None
            self._open_connection()
            now_epoch = time.time() if epoch is None else epoch
            with self.conn:
                self.conn.execute("DELETE FROM snapshots WHERE slot < ?",
                                  (now_epoch - SNAPSHOT_RETENTION_S,))
                self.conn.execute("DELETE FROM aggregates WHERE bucket < ?",
                                  (now_epoch - AGGREGATE_RETENTION_S,))
            self._checkpoint()
            check = self.conn.execute("PRAGMA quick_check").fetchall()
            if check != [("ok",)]:
                raise FatalStorageError("SQLite quick_check did not return ok")
            db_bytes = self.file_bytes()
            total_bytes = self.total_bytes()
            if self._recovery_disabled:
                raise OSError(errno.EIO, "collector storage size check failed")
            if (db_bytes > self.max_bytes - WRITE_HEADROOM or
                    total_bytes > self.total_bytes_cap - WRITE_HEADROOM):
                raise StorageLimitError("collector storage budget still exceeded")
            if shutil.disk_usage(self.root).free < FREE_DISK_RESERVE:
                raise DiskPressureError("free-space reserve is below 64 MiB")
            old_reason = self.pause_reason
            self.history_paused = False
            self.pause_reason = None
            self.storage_pressure = False
            self._recovery_attempts_in_cycle = 0
            self._next_recovery_mono = 0.0
            if not self._flush_pending_aggregates():
                return False
            if self._recovery_disabled:
                return False
            LOG.info("SQLite history recovered: previous_reason=%s attempts=%s "
                     "failed_attempts=%s", old_reason, self.recovery_attempts,
                     self.recovery_failures)
            return True
        except (sqlite3.Error, OSError, FatalStorageError, DiskPressureError,
                StorageLimitError) as exc:
            reason = self._classify_error(exc)
            self.recovery_failures += 1
            self._pause(reason, exc)
            if reason in ("database_corruption_or_fatal", "fatal_filesystem_error"):
                LOG.error("SQLite recovery refused unsafe database; restart or repair "
                          "requires operator action")
                return False
            delay = min(RECOVERY_BACKOFF_BASE_S * (2 ** (attempt - 1)),
                        RECOVERY_BACKOFF_MAX_S)
            if attempt >= RECOVERY_MAX_ATTEMPTS:
                self._recovery_attempts_in_cycle = 0
                delay = RECOVERY_COOLDOWN_S
                LOG.warning("SQLite recovery retry window exhausted after %s failures; "
                            "starting a new bounded window after %.0f seconds",
                            self.recovery_failures, delay)
            self._next_recovery_mono = now_mono + delay
            LOG.warning("SQLite recovery attempt %s/%s failed: reason=%s; retry in %.0fs",
                        attempt, RECOVERY_MAX_ATTEMPTS, reason, delay)
            return False

    def remove_optional_diagnostics(self) -> None:
        directory = self.root / "diagnostics"
        if directory.exists():
            for path in directory.glob("qingping-*.jsonl*"):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    LOG.warning("Could not remove collector diagnostic file: %s",
                                type(exc).__name__)
        try:
            free = shutil.disk_usage(self.root).free
            total = self.total_bytes()
            if total > self.total_bytes_cap or free < FREE_DISK_RESERVE:
                self._pause("disk_pressure" if free < FREE_DISK_RESERVE else "storage_cap")
            else:
                self.storage_pressure = (total > self.total_bytes_cap * 0.8 or
                                         self.file_bytes() > self.max_bytes * 0.8)
        except OSError as exc:
            self._pause("fatal_filesystem_error", exc)

    def close(self) -> None:
        if self.conn is None:
            return
        try:
            self._checkpoint()
        except sqlite3.Error as exc:
            self._pause(self._classify_error(exc), exc)
        finally:
            try:
                self.conn.close()
            except sqlite3.Error as exc:
                LOG.warning("SQLite history close failed (%s)", type(exc).__name__)
            self.conn = None


class DurableOutbox:
    """Coalescing latest-state queue with byte cap and bounded per-update attempts."""

    def __init__(self, root: str | Path, max_bytes: int = OUTBOX_BUDGET,
                 max_attempts: int = 5, max_rows: int = 64):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / "outbox.sqlite3"
        self.max_bytes = max_bytes
        self.max_attempts = max_attempts
        self.max_rows = max_rows
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, timeout=2, check_same_thread=False)
        os.chmod(self.path, 0o600)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA journal_size_limit=1048576")
        self.conn.execute("PRAGMA wal_autocheckpoint=64")
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS pending (
                topic TEXT PRIMARY KEY, payload TEXT NOT NULL, updated REAL NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
                blocked INTEGER NOT NULL DEFAULT 0
            ) WITHOUT ROWID;
        """)
        self.conn.commit()

    def file_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.root.glob("outbox.sqlite3*") if p.is_file())

    def enqueue(self, topic: str, payload: str, now: float | None = None) -> bool:
        with self.lock:
            return self._enqueue_locked(topic, payload, now)

    def _enqueue_locked(self, topic: str, payload: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        encoded = len(topic.encode()) + len(payload.encode())
        if encoded > 64 * 1024:
            return False
        exists = self.conn.execute("SELECT 1 FROM pending WHERE topic=?", (topic,)).fetchone()
        row_count = self.conn.execute("SELECT count(*) FROM pending").fetchone()[0]
        if not exists and (row_count >= self.max_rows or self.file_bytes() >= self.max_bytes):
            return False
        prior = (self.conn.execute("""SELECT payload,updated,attempts,next_attempt,blocked FROM pending
                                  WHERE topic=?""", (topic,)).fetchone() if exists else None)
        try:
            with self.conn:
                self.conn.execute("""INSERT INTO pending(topic,payload,updated,attempts,next_attempt,blocked)
                    VALUES(?,?,?,0,0,0) ON CONFLICT(topic) DO UPDATE SET payload=excluded.payload,
                    updated=excluded.updated, attempts=0, next_attempt=0, blocked=0""",
                                  (topic, payload, now))
            if self.file_bytes() > self.max_bytes:
                with self.conn:
                    if prior:
                        self.conn.execute("""UPDATE pending SET payload=?,updated=?,attempts=?,
                            next_attempt=?,blocked=? WHERE topic=?""", (*prior, topic))
                    else:
                        self.conn.execute("DELETE FROM pending WHERE topic=? AND updated=?",
                                          (topic, now))
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                return False
            return True
        except sqlite3.Error:
            return False

    def next_due(self, now: float | None = None) -> dict[str, Any] | None:
        now = time.time() if now is None else now
        with self.lock:
            row = self.conn.execute("""SELECT topic,payload,updated,attempts FROM pending
                                     WHERE blocked=0 AND next_attempt<=? ORDER BY updated LIMIT 1""",
                                    (now,)).fetchone()
        if not row:
            return None
        topic, payload, updated, attempts = row
        return {"topic": topic, "payload": payload, "updated": updated,
                "attempts": attempts}

    def acknowledge(self, item: dict[str, Any]) -> None:
        with self.lock, self.conn:
            self.conn.execute("DELETE FROM pending WHERE topic=? AND updated=?",
                              (item["topic"], item["updated"]))

    def failed(self, item: dict[str, Any], now: float | None = None) -> None:
        now = time.time() if now is None else now
        attempts = item["attempts"] + 1
        blocked = attempts >= self.max_attempts
        delay = min(2 ** attempts, 60)
        with self.lock, self.conn:
            self.conn.execute("""UPDATE pending SET attempts=?, next_attempt=?, blocked=?
                WHERE topic=? AND updated=?""",
                              (attempts, now + delay, int(blocked), item["topic"], item["updated"]))

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self.conn.close()
