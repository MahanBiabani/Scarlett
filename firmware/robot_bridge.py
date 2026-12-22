# Run on the Raspberry Pi next to the existing :5000 robot server.
# pip install paho-mqtt requests
import json, os, requests, paho.mqtt.client as mqtt

BASE = "scarlett/robot1"
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASSWORD"])
c.will_set(BASE + "/status", "offline", retain=True)

def on_connect(*_):
    c.publish(BASE + "/config", json.dumps({"type": "robot", "name": "Robot"}), retain=True)
    c.publish(BASE + "/status", "online", retain=True)
    c.subscribe(BASE + "/set")

def on_message(_c, _u, m):
    cmd = json.loads(m.payload)
    r = requests.post("http://localhost:5000/move", timeout=3,
                      json={"direction": cmd["direction"], "duration": cmd["duration"]})
    if r.ok:
        c.publish(BASE + "/state", json.dumps({"on": False, "req": cmd["req"]}))

c.on_connect, c.on_message = on_connect, on_message
c.connect(os.environ["MQTT_HOST"])
c.loop_forever()
