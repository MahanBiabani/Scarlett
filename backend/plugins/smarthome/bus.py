"""MQTT link to every smart device.

scarlett/<id>/config  (retained) {"type": "light|door|robot", "name", "has_brightness", "has_color"}
scarlett/<id>/status  (retained) online | offline (last will)
scarlett/<id>/state   (retained) {"on", "brightness", "hue", "req"}
scarlett/<id>/set     command, never retained
"""
import asyncio
import json
import os
import uuid

import paho.mqtt.client as mqtt


class DeviceBus:
    def __init__(self):
        self.devices = {}
        self.listeners = []
        self._pending = {}
        self._loop = None
        self._client = None
        self.error = None

    def start(self):
        """Call from inside the asyncio loop. Safe to call repeatedly."""
        if self._client:
            return
        self._loop = asyncio.get_running_loop()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if os.getenv("MQTT_USER"):
            c.username_pw_set(os.getenv("MQTT_USER"), os.getenv("MQTT_PASSWORD", ""))
        host, port = os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883"))
        guide = "See 'MQTT broker' in the README."

        def on_connect(cl, userdata, flags, rc, props=None):
            if rc.is_failure:
                bad_login = rc.value in (134, 135)
                self.error = ("The MQTT broker rejected the username or password (check MQTT_USER and "
                              "MQTT_PASSWORD in backend/.env). " if bad_login
                              else f"MQTT broker refused the connection ({rc}). ") + guide
                print(f"[MQTT] {self.error}")
                return
            self.error = None
            cl.subscribe([(f"scarlett/+/{t}", 1) for t in ("config", "status", "state")])

        def on_connect_fail(cl, userdata):
            first = self.error is None
            self.error = (f"Cannot reach an MQTT broker at {host}:{port}. Is Mosquitto installed "
                          f"and running? {guide}")
            if first:
                print(f"[MQTT] {self.error}")

        c.on_connect, c.on_connect_fail = on_connect, on_connect_fail
        c.on_message = lambda cl, u, m: self._loop.call_soon_threadsafe(
            self._handle, m.topic, m.payload)
        c.connect_async(host, port)
        c.loop_start()
        self._client = c

    def _handle(self, topic, payload):
        try:
            _, dev_id, kind = topic.split("/")
            text = payload.decode()
            dev = self.devices.setdefault(dev_id, {"id": dev_id, "online": False, "is_on": False})
            if kind == "status":
                dev["online"] = text == "online"
            elif kind == "config":
                cfg = json.loads(text)
                dev.update(alias=str(cfg.get("name", dev_id)), type=cfg.get("type"),
                           has_brightness=bool(cfg.get("has_brightness")),
                           has_color=bool(cfg.get("has_color")))
            else:
                state = json.loads(text)
                dev.update(is_on=bool(state.get("on")), brightness=state.get("brightness"),
                           hsv={"h": state.get("hue", 0)})
                waiter = self._pending.get(state.get("req"))
                if waiter and not waiter.done():
                    waiter.set_result(True)
        except (ValueError, AttributeError) as exc:
            print(f"[MQTT] Bad message on {topic}: {exc}")
            return
        for listener in self.listeners:
            listener(dev_id)

    def list(self, dev_type=None):
        return [d for d in self.devices.values()
                if d.get("type") and (dev_type is None or d["type"] == dev_type)]

    async def command(self, dev_id, dev_type, payload, timeout=4.0):
        """Publish a command and wait for the device to confirm it. Returns (ok, message)."""
        self.start()
        dev = self.devices.get(dev_id)
        if self.error and not self._client.is_connected():
            return False, self.error
        if not dev or dev.get("type") != dev_type:
            return False, f"No {dev_type} with id '{dev_id}'."
        if not dev["online"] or not self._client.is_connected():
            return False, f"'{dev_id}' is offline."
        req = uuid.uuid4().hex[:8]
        waiter = self._pending[req] = self._loop.create_future()
        try:
            # QoS 0, not retained: a door command must never be replayed later.
            self._client.publish(f"scarlett/{dev_id}/set", json.dumps({**payload, "req": req}))
            await asyncio.wait_for(waiter, timeout)
            return True, "confirmed by the device"
        except asyncio.TimeoutError:
            return False, f"'{dev_id}' did not confirm in time."
        finally:
            self._pending.pop(req, None)


bus = DeviceBus()
