#!/usr/bin/env python3
"""Create a fully local synthetic HA runtime using the real product configuration."""
import argparse
import json
from pathlib import Path
import configure


def action(service, target, data=None):
    item = {"action": service, "target": {"entity_id": target}}
    if data:
        item["data"] = data
    return item


def synthetic_package():
    package = {"input_number": {}, "input_boolean": {}, "input_select": {},
               "template": [{"sensor": []}, {"switch": []}, {"number": []}, {"select": []}]}
    sensors, switches, numbers, selects = [next(iter(x.values())) for x in package["template"]]
    for room in configure.ROOMS:
        prefix = "demo_" + room
        for source in ("xiaomi", "ble"):
            package["input_boolean"][prefix+"_"+source+"_online"] = {"name": prefix+" "+source+" online", "initial": True}
        package["input_boolean"][prefix+"_power"] = {"name": prefix+" simulated purifier", "initial": False}
        package["input_select"][prefix+"_mode"] = {"name": prefix+" simulated mode", "options": ["Manual", "Auto", "Sleep"], "initial": "Manual"}
        package["input_number"][prefix+"_level"] = {"min":1,"max":14,"step":1,"initial":3,"name":prefix+" simulated fan level"}
        for field, initial, minimum, maximum, unit in (
            ("pm25", 6 if room=="room_a" else 9, 0, 1000, "µg/m³"),
            ("pm10", 11, 0, 1000, "µg/m³"), ("co2", 650, 200, 5000, "ppm"),
            ("temperature", 22, 0, 50, "°C"), ("humidity", 48, 0, 100, "%"),
            ("filter", 82, 0, 100, "%")):
            key = prefix+"_"+field
            package["input_number"][key]={"name":key,"min":minimum,"max":maximum,"step":1,"initial":initial}
            sensors.append({"name":key,"unique_id":key,"default_entity_id":"sensor."+key,
                            "unit_of_measurement":unit,"state":"{{ states('input_number."+key+"') | float(0) }}",
                            "availability":"{{ is_state('input_boolean."+prefix+"_xiaomi_online','on') }}"})
            if field in ("pm25","pm10","co2"):
                ble_key=prefix+"_ble_"+field
                package["input_number"][ble_key]={"name":ble_key,"min":minimum,"max":maximum,"step":1,"initial":initial}
                sensors.append({"name":ble_key,"unique_id":ble_key,
                    "default_entity_id":"sensor.qingping_ble_shadow_"+room+"_"+field,"unit_of_measurement":unit,
                    "state":"{{ states('input_number."+ble_key+"') | float(0) }}",
                    "availability":"{{ is_state('input_boolean."+prefix+"_ble_online','on') }}"})
        power="input_boolean."+prefix+"_power"
        mode="input_select."+prefix+"_mode"
        level="input_number."+prefix+"_level"
        switches.append({"name":prefix+" purifier","unique_id":prefix+"_purifier",
            "default_entity_id":"switch."+prefix+"_purifier","state":"{{ is_state('"+power+"','on') }}",
            "turn_on":[action("input_boolean.turn_on",power)],"turn_off":[action("input_boolean.turn_off",power)]})
        numbers.append({"name":prefix+" level","unique_id":prefix+"_fan_level","default_entity_id":"number."+prefix+"_level",
            "state":"{{ states('"+level+"') | int(1) }}","min":1,"max":14,"step":1,
            "set_value":[action("input_number.set_value",level,{"value":"{{ value }}"})]})
        selects.append({"name":prefix+" mode","unique_id":prefix+"_fan_mode","default_entity_id":"select."+prefix+"_mode",
            "state":"{{ states('"+mode+"') }}","options":"{{ ['Manual','Auto','Sleep'] }}",
            "select_option":[action("input_select.select_option",mode,{"option":"{{ option }}"})]})
    package["input_number"]["demo_outdoor_pm25"]={"name":"Synthetic outdoor PM2.5","min":0,"max":150,"step":1,"initial":18}
    outdoor="states('input_number.demo_outdoor_pm25') | float(0)"
    current="{% set pm = "+outdoor+" %} {{ {'values':[{'name':'PM1','value':pm/2},{'name':'PM25','value':pm},{'name':'PM10','value':pm*1.5}], 'standards':[{'name':'WHO','pollutant':'PM25','percent':pm/15*100},{'name':'WHO','pollutant':'PM10','percent':pm/45*150}], 'indexes':[{'name':'AIRLY_CAQI','value':pm*2,'description':'Synthetic observation'}], 'tillDateTime':now().isoformat()} }}"
    forecast = ("{% set pm = "+outdoor+" %}{% set ns = namespace(slots=[]) %}"
                "{% for i in range(3) %}{% set ns.slots = ns.slots + "
                "[{'fromDateTime':(now()+timedelta(hours=i)).isoformat(),"
                "'tillDateTime':(now()+timedelta(hours=i+1)).isoformat(),"
                "'values':[{'name':'PM25','value':pm}],"
                "'standards':[{'name':'WHO','pollutant':'PM25','percent':pm/15*100}]}] %}"
                "{% endfor %}{{ ns.slots }}")
    sensors.extend([{"name":"Synthetic outdoor air","unique_id":"demo_airly","default_entity_id":"sensor.airly_outdoor_pm_pct",
                     "state":"{{ ("+outdoor+") / 15 * 100 }}","unit_of_measurement":"%",
                     "attributes":{"current":current,"forecast":forecast}},
                    {"name":"Synthetic wind","unique_id":"demo_weather","default_entity_id":"sensor.open_meteo_wind",
                     "state":"{{ 3.2 }}","unit_of_measurement":"m/s",
                     "attributes":{"current":"{{ {'temperature_2m':12,'wind_speed_10m':3.2} }}","hourly":"{{ {} }}"}}])
    return package


def build_demo(output, settings=None):
    if settings is None:
        settings = json.loads((configure.ROOT / "settings.example.json").read_text())
    else:
        settings = json.loads(json.dumps(settings))
    for room in configure.ROOMS:
        r = settings["rooms"][room]
        prefix = "demo_"+room
        for field in ("pm25","pm10","co2","temperature","humidity","filter"):
            r[field]="sensor."+prefix+"_"+field
        for field, domain in (("purifier","switch"),("mode","select"),("level","number")):
            r[field]=domain+"."+prefix+"_"+field
    result=configure.build(settings,output)
    config=result/"configuration.yaml"
    text=config.read_text().replace("homeassistant:\n","homeassistant:\n  packages:\n    synthetic_demo: !include demo.yaml\n",1)
    config.write_text(text)
    (result/"demo.yaml").write_text(json.dumps(synthetic_package(),ensure_ascii=False,indent=2)+"\n")
    dash=result/"dashboard.yaml"
    data=json.loads(dash.read_text())
    cards=data["views"][0]["cards"]
    cards[0]["location"]="Synthetic outdoor station (no live provider)"
    cards.append({"type":"entities","title":"Synthetic scenario controls — no hardware",
        "entities":["input_number.demo_outdoor_pm25"]+
        [domain+".demo_"+room+"_"+field for room in configure.ROOMS for domain,field in (
            ("input_number","pm25"),("input_number","pm10"),("input_number","co2"),
            ("input_boolean","xiaomi_online"),("input_boolean","ble_online"))]})
    dash.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("runtime"))
    build_demo(parser.parse_args().output)
    print("Synthetic runtime created. No physical device or external provider is configured.")
