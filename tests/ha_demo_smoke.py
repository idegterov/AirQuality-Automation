"""Run only INSIDE a disposable, network-isolated synthetic Home Assistant container."""
import json
import secrets
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE="http://127.0.0.1:8123"
TOKEN=None


def req(path, data=None, form=False):
    headers={}
    if TOKEN:
        headers["Authorization"]="Bearer "+TOKEN
    if data is not None:
        headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
        data=urlencode(data).encode() if form else json.dumps(data).encode()
    with urlopen(Request(BASE+path,data=data,headers=headers),timeout=10) as response:
        return json.loads(response.read())


def wait_for(check, seconds=45):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        try:
            if check():
                return
        except (OSError,ValueError,KeyError):
            pass
        time.sleep(1)
    raise RuntimeError("synthetic runtime assertion timed out")


def state(entity):
    return req("/api/states/"+entity)["state"]


def service(domain, action, entity, **data):
    req("/api/services/"+domain+"/"+action,{"entity_id":entity,**data})


def main():
    global TOKEN
    wait_for(lambda: isinstance(req("/api/onboarding"),list),120)
    user=req("/api/onboarding/users",{"client_id":BASE+"/","name":"Synthetic Demo","username":"demo",
        "password":secrets.token_urlsafe(24),"language":"en"})
    auth=req("/auth/token",{"grant_type":"authorization_code","code":user["auth_code"],
        "client_id":BASE+"/"},form=True)
    TOKEN=auth["access_token"]
    wait_for(lambda: state("sensor.demo_room_a_pm25")=="6.0" or float(state("sensor.demo_room_a_pm25"))==6,90)
    print("Synthetic Home Assistant startup and actual entities: PASS")
    wait_for(lambda: state("input_select.airly_outdoor_alert_status")=="good",90)
    service("input_number","set_value","input_number.demo_outdoor_pm25",value=32)
    wait_for(lambda: state("input_select.airly_outdoor_alert_status")=="bad")
    service("input_number","set_value","input_number.demo_outdoor_pm25",value=18)
    wait_for(lambda: state("input_select.airly_outdoor_alert_status")=="good")
    assert all(state("switch.demo_"+room+"_purifier")=="off" for room in ("room_a","room_b"))
    print("Outdoor worsening and recovery advisory transitions without purifier commands: PASS")
    service("input_boolean","turn_on","input_boolean.air_automation_room_a_enabled")
    service("input_number","set_value","input_number.demo_room_a_pm25",value=30)
    wait_for(lambda: state("switch.demo_room_a_purifier")=="on")
    assert state("switch.demo_room_b_purifier")=="off"
    print("Emergency activation and room independence: PASS")
    service("input_boolean","turn_on","input_boolean.air_manual_override")
    service("input_boolean","turn_on","input_boolean.air_automation_room_b_enabled")
    service("input_number","set_value","input_number.demo_room_b_pm25",value=40)
    time.sleep(3)
    assert state("switch.demo_room_b_purifier")=="off"
    print("Manual override: PASS")
    service("input_boolean","turn_on","input_boolean.air_ble_first_room_a")
    service("input_boolean","turn_off","input_boolean.demo_room_a_xiaomi_online")
    wait_for(lambda:state("sensor.air_indoor_source_room_a")=="ble")
    service("input_boolean","turn_off","input_boolean.demo_room_a_ble_online")
    wait_for(lambda:state("sensor.air_indoor_source_room_a")=="none")
    service("input_boolean","turn_on","input_boolean.demo_room_a_xiaomi_online")
    wait_for(lambda:state("sensor.air_indoor_source_room_a")=="xiaomi")
    print("Source loss, BLE fallback, both unavailable, and recovery: PASS")


if __name__=="__main__":
    main()
