"""Synthetic tests against the actual portable configuration generator and collector."""
import copy
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import yaml
from jinja2.nativetypes import NativeEnvironment

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import configure
import qingping_ble_collector as collector


class PortableConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads((ROOT / "settings.example.json").read_text())
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "runtime"

    def test_default_is_local_and_no_provider_or_telegram_required(self):
        configure.build(self.settings, self.output)
        config = (self.output / "configuration.yaml").read_text()
        self.assertNotIn("\nrest:\n", config)
        self.assertNotIn("\nmqtt:\n", config)
        self.assertNotIn("airly_api_key", (self.output / "secrets.yaml").read_text())
        self.assertIn("filename: dashboard.yaml", config)
        self.assertEqual(len(json.loads((self.output / "dashboard.yaml").read_text())["views"][0]["cards"]), 4)
        auto = (self.output / "automations.yaml").read_text()
        self.assertIn("persistent_notification.create", auto)
        self.assertNotIn("telegram_bot.send_message", auto)
        self.assertEqual((self.output / "secrets.yaml").stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            configure.build(self.settings, self.output)

    def test_custom_quiet_hours_and_thresholds(self):
        self.settings["quiet_hours"] = {"start": "21:30", "end": "06:15"}
        self.settings["control"] = {"start_percent": 85, "stop_percent": 45}
        self.settings["rooms"]["room_a"]["emergency_start_percent"] = 120
        self.settings["rooms"]["room_b"]["emergency_start_percent"] = 150
        configure.build(self.settings, self.output)
        automations = yaml.safe_load((self.output / "automations.yaml").read_text())
        ctl = automations[0]
        self.assertEqual([x["above"] for x in ctl["triggers"] if x["trigger"] == "numeric_state"], [119.9,149.9])
        v = ctl["actions"][0]["variables"]
        self.assertEqual([x["emergency_on_pm_pct"] for x in v["rooms"]], [120,150])
        self.assertEqual((v["start_pm_pct"], v["stop_pm_pct"]), (85,45))
        expr = NativeEnvironment().from_string(v["night"])
        for hour, minute, night in ((21,29,False),(21,30,True),(6,14,True),(6,15,False),(12,0,False)):
            self.assertEqual(expr.render(now=lambda:datetime(2030,1,1,hour,minute)), night)

    def test_daytime_quiet_hours_and_disabled_interval(self):
        source = (ROOT / "config/automations.yaml").read_text()
        for start,end,expected in (("09:00","10:00",True),("09:00","09:00",False)):
            self.settings["quiet_hours"]={"start":start,"end":end}
            ctl = yaml.safe_load(configure.render_automations(source,self.settings))[0]
            expr = NativeEnvironment().from_string(ctl["actions"][0]["variables"]["night"])
            self.assertEqual(expr.render(now=lambda:datetime(2030,1,1,9,30)),expected)

    def test_mapping_is_consistent_across_automation_dashboard_and_telemetry(self):
        room = self.settings["rooms"]["room_a"]
        room.update(name="Office", pm25="sensor.synthetic_indoor_pm", purifier="switch.synthetic_fan",
                    level="number.synthetic_level", mode="select.synthetic_mode")
        self.settings["telemetry"]["retention_days"]=3
        self.settings["home"]["time_zone"]="Etc/UTC"
        configure.build(self.settings,self.output)
        config=(self.output/"configuration.yaml").read_text()
        self.assertIn(room["pm25"],config)
        auto=(self.output/"automations.yaml").read_text()
        self.assertIn(room["purifier"],auto)
        self.assertIn(room["level"],auto)
        self.assertIn(room["mode"],auto)
        dash=json.loads((self.output/"dashboard.yaml").read_text())
        self.assertEqual(dash["views"][0]["cards"][1]["name"],"Office")
        self.assertEqual(dash["views"][0]["cards"][1]["fan"],room["purifier"])
        spec=importlib.util.spec_from_file_location("portable_telemetry",self.output/"telemetry/air-telemetry.py")
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIn(room["pm25"],module.entity_map())
        self.assertIn(room["purifier"],module.entity_map())
        self.assertEqual(module.RETENTION_SECONDS,3*86400)

    def test_rejects_unsafe_or_inconsistent_settings(self):
        for key,value in (("pm25","sensor.invalid\ninjection"),("purifier","sensor.wrong_domain"),
                          ("emergency_start_percent",30),("name","unsafe: name")):
            s=copy.deepcopy(self.settings)
            s["rooms"]["room_a"][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                configure.validate(s)
        s=copy.deepcopy(self.settings);s["rooms"]["room_a"]["pm25"]=s["rooms"]["room_b"]["pm25"]
        with self.assertRaises(ValueError):
            configure.validate(s)

    def test_optional_mqtt_uses_room_neutral_entity_ids(self):
        address=":".join(["02","00","00","00","00","01"])
        self.settings["rooms"]["room_a"]["ble_device"]=address
        configure.build(self.settings,self.output)
        mqtt=json.loads((self.output/"mqtt.yaml").read_text())
        self.assertEqual(len(mqtt["sensor"]),3)
        self.assertEqual(mqtt["sensor"][0]["default_entity_id"],"sensor.qingping_ble_shadow_room_a_pm25")
        self.assertTrue(mqtt["sensor"][0]["state_topic"].endswith(address.replace(":","")+"/state"))
        self.assertEqual(mqtt["sensor"][0]["expire_after"],90)

    def test_optional_providers_and_recipient(self):
        self.settings["providers"]["weather"]={"url":"https://example.invalid/weather"}
        self.settings["notifications"]["entity"]="notify.synthetic"
        configure.build(self.settings,self.output)
        config=(self.output/"configuration.yaml").read_text()
        self.assertNotIn("airly_resource_url",config)
        self.assertIn("weather_resource_url",config)
        auto=yaml.safe_load((self.output/"automations.yaml").read_text())
        self.assertIn("notify.send_message",str(auto))
        self.assertIn("notify.synthetic",str(auto))


class PortableBLETests(unittest.TestCase):
    def test_explicit_allowlist(self):
        with self.assertRaises(SystemExit):
            collector.parse_args([])
        address=":".join(["02","00","00","00","00","02"])
        _, devices=collector.parse_args(["--device",address])
        self.assertEqual(devices,(address,))
        with self.assertRaises(SystemExit):
            collector.parse_args(["--device",address,"--device",address])

    def test_synthetic_frame_decoding(self):
        frame=bytes([0,14,0,0,0,0,0,0,18,4])+struct.pack("<HH",12,20)+bytes([19,2])+struct.pack("<H",1100)
        self.assertEqual(collector.decode_payload(frame),{"pm25":12,"pm10":20,"co2":1100})
        self.assertIsNone(collector.decode_payload(frame[:-1]))


if __name__=="__main__":
    unittest.main()
