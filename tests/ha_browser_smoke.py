"""Actual synthetic HA dashboard rendering. Never point at an existing installation."""
import json
import secrets
import time
import struct
import zlib
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8123"

def request(path, data=None, token=None, form=False):
    headers = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    payload = (urlencode(data).encode() if form else json.dumps(data).encode()) if data is not None else None
    with urlopen(Request(BASE+path, data=payload, headers=headers), timeout=10) as response:
        return json.loads(response.read())

def normalize_screenshot(path):
    """Remove Chromium's non-identifying sRGB chunk; fail on every other extra chunk."""
    raw = path.read_bytes()
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    result = bytearray(raw[:8])
    offset = 8
    while offset < len(raw):
        length, kind = struct.unpack_from(">I4s", raw, offset)
        end = offset + length + 12
        assert end <= len(raw)
        assert zlib.crc32(raw[offset+4:end-4]) == struct.unpack_from(">I", raw, end-4)[0]
        if kind in (b"IHDR", b"IDAT", b"IEND"):
            result.extend(raw[offset:end])
        elif kind != b"sRGB" or length != 1:
            raise RuntimeError("Unexpected screenshot metadata or chunk")
        offset = end
    assert kind == b"IEND" and offset == len(raw)
    path.write_bytes(result)


def main():
    deadline = time.monotonic() + 120
    last_error = "unexpected onboarding response"
    while time.monotonic() < deadline:
        try:
            if isinstance(request("/api/onboarding"), list):
                break
        except (OSError, ValueError) as exc:
            last_error = type(exc).__name__
            if isinstance(exc, HTTPError):
                last_error += f" ({exc.code})"
        time.sleep(1)
    else:
        raise RuntimeError(f"Synthetic frontend did not start: {last_error}")
    account = request("/api/onboarding/users", {"client_id": BASE+"/", "name":"Synthetic Demo", "username":"demo",
        "password":secrets.token_urlsafe(24), "language":"en"})
    auth = request("/auth/token", {"grant_type":"authorization_code","code":account["auth_code"],
        "client_id":BASE+"/"}, form=True)
    for step in request("/api/onboarding"):
        if step.get("done"):
            continue
        name = step["step"]
        if name == "user":
            continue
        data = {"client_id":BASE+"/","redirect_uri":BASE+"/"} if name == "integration" else {}
        request("/api/onboarding/"+name, data, auth["access_token"])
    auth.update(hassUrl=BASE,clientId=BASE+"/",expires=int(time.time()*1000)+auth["expires_in"]*1000)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width":1440,"height":1200}, device_scale_factor=1)
        page.add_init_script("localStorage.setItem('hassTokens', " + json.dumps(json.dumps(auth)) + ");")
        page.goto(BASE+"/air-quality/overview", wait_until="domcontentloaded",timeout=60000)
        page.locator("air-quality-card").wait_for(timeout=90000)
        page.locator("room-air-card").nth(1).wait_for(timeout=90000)
        page.wait_for_function("""() => {
          const walk = (root) => Array.from(root.querySelectorAll("*")).flatMap(el => [el, ...(el.shadowRoot ? walk(el.shadowRoot) : [])]);
          const cards = walk(document).filter(el => el.localName === "room-air-card");
          const outdoor = walk(document).find(el => el.localName === "air-quality-card");
          return cards.length === 2 && cards.every(el => el.shadowRoot &&
            el.shadowRoot.textContent.includes("CO₂") &&
            el.shadowRoot.textContent.includes("Notification · Above 1,000 ppm")) &&
            outdoor && outdoor.shadowRoot && outdoor.shadowRoot.querySelectorAll(".forecast .cell").length === 3;
        }""", timeout=60000)
        page.screenshot(path="dashboard-synthetic.png", animations="disabled")
        normalize_screenshot(Path("dashboard-synthetic.png"))
        print("Actual HA dashboard: one outdoor and two indoor custom cards rendered in Chromium")
        browser.close()

if __name__ == "__main__":
    main()
