#!/usr/bin/env bash
# Disposable local synthetic broker; never use an existing broker or credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d)"
name="airquality-mqtt-smoke-${GITHUB_RUN_ID:-$$}"
image="eclipse-mosquitto:2.0"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true; sudo rm -rf -- "$work"' EXIT
chmod 755 "$work"
docker pull "$image"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=AirQuality-Synthetic-CA \
  -keyout "$work/ca.key" -out "$work/ca.crt" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj /CN=AirQuality-Synthetic-Broker \
  -keyout "$work/server.key" -out "$work/server.csr" >/dev/null 2>&1
printf 'subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' > "$work/server.ext"
openssl x509 -req -in "$work/server.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" \
  -CAcreateserial -days 1 -extfile "$work/server.ext" -out "$work/server.crt" >/dev/null 2>&1
collector_password="$(openssl rand -hex 24)"
reader_password="$(openssl rand -hex 24)"
docker run --rm --network none --user 0:0 -v "$work:/secrets" --entrypoint mosquitto_passwd \
  "$image" -b -c /secrets/passwords collector "$collector_password"
docker run --rm --network none --user 0:0 -v "$work:/secrets" --entrypoint mosquitto_passwd \
  "$image" -b /secrets/passwords homeassistant "$reader_password"
sudo chown 1883:1883 "$work/server.key" "$work/passwords"
sudo chmod 600 "$work/server.key" "$work/passwords"
chmod 644 "$work/server.crt" "$work/ca.crt"
docker run -d --name "$name" --network none \
  -v "$PWD/transport/mqtt/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" \
  -v "$PWD/transport/mqtt/acl:/mosquitto/config/acl:ro" \
  -v "$work:/mosquitto/secrets:ro" "$image" >/dev/null
docker inspect -f '{{.HostConfig.NetworkMode}}' "$name" | grep -Fx none
pid="$(docker inspect -f '{{.State.Pid}}' "$name")"
test "$pid" -gt 0
python="$(command -v python3)"
sudo nsenter --target "$pid" --net -- sudo -u "$(id -un)" -H -- env \
  QINGPING_MQTT_USER=collector QINGPING_MQTT_PASSWORD="$collector_password" \
  AQ_MQTT_READER_PASSWORD="$reader_password" "$python" tests/mqtt_transport_smoke.py "$work/ca.crt"
