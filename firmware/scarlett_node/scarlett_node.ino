// NodeMCU ESP8266 -> Scarlett light or door.
// Libraries (Library Manager): PubSubClient, ArduinoJson 7 or newer.
// Board: NodeMCU 1.0 (ESP-12E Module). Serial Monitor: 115200 baud.
#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

// ---- Choose what this device is -------------------------------------------
#define MODE_RGB   1   // RGB LED (common cathode): R=D5 G=D6 B=D7, brightness + colour
#define MODE_RELAY 2   // on/off output on RELAY_PIN (lamp relay or built-in LED)
#define MODE_DOOR  3   // door lock relay on RELAY_PIN (shows up as a door in Scarlett)
#define MODE MODE_RGB

// Used by MODE_RELAY and MODE_DOOR. Safe pins: D1, D2, D5, D6, D7.
// Avoid D3, D4, D8 for relays: they affect boot. Exception: D4 is the built-in LED.
#define RELAY_PIN D1
#define RELAY_ON HIGH  // LOW for active-low relay boards. The built-in LED is active-low too.
// Built-in LED example: RELAY_PIN D4 (next to the WiFi chip) or D0 (near USB), RELAY_ON LOW.

// ---- Your network (do not commit real values) -------------------------------
const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* MQTT_HOST = "192.168.1.10";   // IP of the computer running Mosquitto (not 127.0.0.1)
const char* MQTT_USER = "scarlett";
const char* MQTT_PASS = "YOUR_MQTT_PASSWORD";

// ---- This device ---------------------------------------------------------------
const char* DEVICE_ID = "room_light";     // unique per device, no spaces or /
const char* DEVICE_NAME = "Room light";   // name shown in Scarlett

WiFiClient net;
PubSubClient mqtt(net);
bool on = false;
int brightness = 100, hue = 0, sat = 0;

String topic(const char* leaf) { return String("scarlett/") + DEVICE_ID + "/" + leaf; }

void apply() {
#if MODE == MODE_RGB
  float v = on ? brightness * 2.55f : 0, s = sat / 100.0f;
  auto channel = [&](int n) {
    float k = fmod(n + hue / 60.0f, 6.0f);
    return (int)(v * (1 - s * max(0.0f, min(min(k, 4 - k), 1.0f))));
  };
  analogWrite(D5, channel(5));
  analogWrite(D6, channel(3));
  analogWrite(D7, channel(1));
#else
  digitalWrite(RELAY_PIN, on ? RELAY_ON : !RELAY_ON);
#endif
}

void publishState(const char* req) {
  JsonDocument doc;
  doc["on"] = on; doc["brightness"] = brightness; doc["hue"] = hue; doc["req"] = req;
  char out[160];
  serializeJson(doc, out);
  mqtt.publish(topic("state").c_str(), out, true);
}

void onCommand(char*, byte* payload, unsigned int len) {
  Serial.printf("cmd: %.*s\n", len, (const char*)payload);
  JsonDocument doc;
  if (deserializeJson(doc, payload, len)) return;
  if (doc["on"].is<bool>()) on = doc["on"];
  if (doc["brightness"].is<int>()) brightness = constrain(doc["brightness"].as<int>(), 0, 100);
  if (doc["hue"].is<int>()) hue = constrain(doc["hue"].as<int>(), 0, 360);
  if (doc["sat"].is<int>()) sat = constrain(doc["sat"].as<int>(), 0, 100);
  apply();
  publishState(doc["req"] | "");
}

void connectMqtt() {
  Serial.printf("MQTT -> %s ... ", MQTT_HOST);
  if (!mqtt.connect(DEVICE_ID, MQTT_USER, MQTT_PASS, topic("status").c_str(), 1, true, "offline")) {
    // -2: broker unreachable (wrong IP, firewall, broker bound to localhost)
    //  4: bad username or password,  5: not authorised
    Serial.printf("failed, state=%d\n", mqtt.state());
    delay(2000);
    return;
  }
  Serial.println("connected");
  JsonDocument cfg;
  cfg["type"] = MODE == MODE_DOOR ? "door" : "light";
  cfg["name"] = DEVICE_NAME;
  cfg["has_brightness"] = MODE == MODE_RGB;
  cfg["has_color"] = MODE == MODE_RGB;
  char out[200];
  serializeJson(cfg, out);
  mqtt.publish(topic("config").c_str(), out, true);
  mqtt.publish(topic("status").c_str(), "online", true);
  publishState("");
  mqtt.subscribe(topic("set").c_str());
}

void setup() {
  Serial.begin(115200);
  Serial.println("\nScarlett node starting");
#if MODE == MODE_RGB
  analogWriteRange(255);
  pinMode(D5, OUTPUT); pinMode(D6, OUTPUT); pinMode(D7, OUTPUT);
#else
  digitalWrite(RELAY_PIN, !RELAY_ON);   // start in the safe (off/closed) state
  pinMode(RELAY_PIN, OUTPUT);
#endif
  apply();
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  mqtt.setServer(MQTT_HOST, 1883);
  mqtt.setBufferSize(512);
  mqtt.setCallback(onCommand);
}

bool wifiWasUp = false;

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    wifiWasUp = false;
    Serial.print('.');
    delay(500);
    return;
  }
  if (!wifiWasUp) {
    wifiWasUp = true;
    Serial.printf("\nWiFi OK, IP %s\n", WiFi.localIP().toString().c_str());
  }
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();
}
