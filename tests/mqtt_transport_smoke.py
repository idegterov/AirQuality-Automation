"""Synthetic decoder -> actual collector -> authenticated TLS broker -> mapped subscriber."""
import json
import os
from pathlib import Path
import ssl
import struct
import sys
import tempfile
import threading
import time

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import configure
from qingping_ble_collector import Collector, ShadowMQTT
from qingping_ble_storage import DurableOutbox

HOST = "127.0.0.1"
PORT = 8883
PREFIX = "air-automation/shadow/qingping"


def main(ca):
    settings = json.loads((ROOT / "settings.example.json").read_text())
    address = ":".join(["02", "00", "00", "00", "00", "03"])
    settings["rooms"]["room_a"]["ble_device"] = address
    mapped = configure.mqtt_config(settings)["sensor"]
    assert len(mapped) == 3
    state_topic = mapped[0]["state_topic"]
    availability = [a["topic"] for a in mapped[0]["availability"]]
    topics = [state_topic, *availability]
    assert all(s["state_topic"] == state_topic for s in mapped)
    seen = {}
    condition = threading.Condition()
    subscribed = threading.Event()
    reader = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="synthetic-reader", protocol=mqtt.MQTTv311)
    reader.username_pw_set("homeassistant", os.environ["AQ_MQTT_READER_PASSWORD"])
    reader.tls_set_context(ssl.create_default_context(cafile=ca))

    def on_connect(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe([(topic, 1) for topic in topics])

    def on_subscribe(client, userdata, mid, reasons, properties):
        if not any(reason.is_failure for reason in reasons):
            subscribed.set()

    def on_message(client, userdata, message):
        with condition:
            seen[message.topic] = message.payload.decode()
            condition.notify_all()

    def wait(check, timeout=30):
        with condition:
            assert condition.wait_for(check, timeout), "Expected broker message not received"

    reader.on_connect = on_connect
    reader.on_subscribe = on_subscribe
    reader.on_message = on_message
    deadline = time.monotonic() + 30
    while True:
        try:
            reader.connect(HOST, PORT)
            break
        except ConnectionRefusedError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)
    reader.loop_start()
    try:
        assert subscribed.wait(15), "Authenticated subscriber could not subscribe"
        with tempfile.TemporaryDirectory() as tmp:
            publisher = ShadowMQTT(HOST, PORT, "synthetic-collector", ca,
                                   PREFIX, DurableOutbox(tmp))
            collector = Collector((address,), None, publisher)
            try:
                assert publisher.connected.wait(15), "Authenticated collector did not connect"
                frame = (bytes([0, 14, 0, 0, 0, 0, 0, 0, 1, 4]) +
                         struct.pack("<hH", 221, 450) +
                         bytes([18, 4]) + struct.pack("<HH", 12, 20) +
                         bytes([19, 2]) + struct.pack("<H", 1100))
                assert collector.receive(address, frame, -45)
                collector.flush()
                wait(lambda: state_topic in seen and all(seen.get(t) == "online" for t in availability))
                payload = json.loads(seen[state_topic])
                assert payload["status"] == "available"
                assert payload["values"]["pm25"] == 12
                assert payload["values"]["pm10"] == 20
                assert payload["values"]["co2"] == 1100
                assert {s["default_entity_id"] for s in mapped} == {
                    "sensor.qingping_ble_shadow_room_a_pm25",
                    "sensor.qingping_ble_shadow_room_a_pm10",
                    "sensor.qingping_ble_shadow_room_a_co2"}
            finally:
                publisher.stop(collector.states.values())
            wait(lambda: all(seen.get(t) == "offline" for t in availability))
        print("Synthetic BLE decoder, actual collector, authenticated TLS broker, mapped subscriber and offline availability: PASS")
    finally:
        reader.disconnect()
        reader.loop_stop()


if __name__ == "__main__":
    main(sys.argv[1])
