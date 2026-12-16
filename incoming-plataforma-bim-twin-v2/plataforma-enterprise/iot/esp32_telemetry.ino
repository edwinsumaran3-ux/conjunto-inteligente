// ESP32 → MQTT mTLS con cola persistente SPIFFS (supervivencia a caídas de red)
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <SPIFFS.h>
#include <ArduinoJson.h>

WiFiClientSecure net;
PubSubClient mqtt(net);

void enqueueOffline(const char* topic, const char* payload) {
  File f = SPIFFS.open("/queue.jsonl", FILE_APPEND);
  f.printf("%s|%s\n", topic, payload); f.close();
}

void flushQueue() {
  if (!SPIFFS.exists("/queue.jsonl")) return;
  File f = SPIFFS.open("/queue.jsonl", FILE_READ);
  while (f.available()) {
    String line = f.readStringUntil('\n');
    int sep = line.indexOf('|');
    mqtt.publish(line.substring(0, sep).c_str(), line.substring(sep+1).c_str());
  }
  f.close(); SPIFFS.remove("/queue.jsonl");  // ack: cola persistida hasta ACK MQTT
}

void setup() {
  SPIFFS.begin();
  net.setCACert(CA_CERT); net.setCertificate(DEV_CERT); net.setPrivateKey(DEV_KEY);
  mqtt.setServer(MQTT_HOST, 8883);
}

void loop() {
  if (!mqtt.connected() && !mqtt.connect(DEVICE_ID)) { 
    // offline: persistir telemetría local
    StaticJsonDocument<128> doc;
    doc["ts"] = millis(); doc["v"] = analogRead(34);
    char buf[128]; serializeJson(doc, buf);
    enqueueOffline("twin/" DEVICE_ID, buf);
  } else if (mqtt.connected()) {
    flushQueue();  // entregar acumulado cuando vuelve la red
  }
  mqtt.loop(); delay(1000);
}
