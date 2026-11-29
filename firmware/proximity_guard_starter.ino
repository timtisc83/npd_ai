/*
  Proximity Guard starter sketch
  Target: Arduino Nano ESP32
  Upload: Arduino IDE over USB (not OTA)

  Install the Soldered Ultrasonic Distance Sensor easyC library from Library Manager.
  The sensor returns distance in centimeters. Verify module polarity and pin wiring
  against the supplied kit before powering the circuit.
*/
#include <Wire.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Ultrasonic-distance-sensor-easyC-SOLDERED.h>

// Replace these placeholders with the workshop Wi-Fi credentials.
// Never commit real Wi-Fi credentials to the repository.
const char* WIFI_SSID = "YOUR_WORKSHOP_SSID";
const char* WIFI_PASSWORD = "YOUR_WORKSHOP_PASSWORD";

const int PIN_LED_RED = D2;
const int PIN_LED_GREEN = D3;
const int PIN_BUZZER = D4;
const int ALERT_DISTANCE_CM = 50;
const int DANGER_DISTANCE_CM = 20;

Ultrasonic_Sensor us;
WebServer server(80);
int distanceCm = -1;
unsigned long lastMeasure = 0;
unsigned long lastBlink = 0;
bool redBlinkState = false;

int measureDistance() {
  us.takeMeasure();
  delay(60);  // The library documentation allows up to 38 ms.
  return us.getDistance();  // Returns centimeters.
}

void updateLED(int cm) {
  if (cm < 0) {
    digitalWrite(PIN_LED_GREEN, LOW);
    digitalWrite(PIN_LED_RED, HIGH);  // Sensor error: fail visibly.
  } else if (cm > ALERT_DISTANCE_CM) {
    digitalWrite(PIN_LED_RED, LOW);
    digitalWrite(PIN_LED_GREEN, HIGH);
  } else if (cm > DANGER_DISTANCE_CM) {
    digitalWrite(PIN_LED_GREEN, LOW);
    if (millis() - lastBlink >= 500) {
      lastBlink = millis();
      redBlinkState = !redBlinkState;
      digitalWrite(PIN_LED_RED, redBlinkState ? HIGH : LOW);
    }
  } else {
    digitalWrite(PIN_LED_GREEN, LOW);
    digitalWrite(PIN_LED_RED, HIGH);
  }
}

void updateBuzzer(int cm) {
  // KY-012 is an active buzzer. This simple baseline is intentionally on/off.
  // Teams should tune behavior to their measurable specs and user context.
  digitalWrite(PIN_BUZZER, (cm >= 0 && cm <= ALERT_DISTANCE_CM) ? HIGH : LOW);
}

void handleRoot() {
  String page = "<!doctype html><html><meta name='viewport' content='width=device-width'>";
  page += "<title>Proximity Guard</title><body style='font:18px system-ui;max-width:600px;margin:2rem auto;padding:1rem'>";
  page += "<h1>Proximity Guard</h1><p>Distance: <b id='d'>--</b> cm</p>";
  page += "<p>Alert: <b id='a'>--</b></p><p>Refreshes locally from the Nano ESP32.</p>";
  page += "<script>async function u(){try{let x=await fetch('/status'),d=await x.json();document.querySelector('#d').textContent=d.distance_cm;document.querySelector('#a').textContent=d.alert?'ACTIVE':'clear'}catch(e){}}u();setInterval(u,500)</script>";
  page += "</body></html>";
  server.send(200, "text/html; charset=utf-8", page);
}

void handleStatus() {
  String json = "{\"distance_cm\":" + String(distanceCm) + ",\"alert\":";
  json += (distanceCm >= 0 && distanceCm <= ALERT_DISTANCE_CM) ? "true}" : "false}";
  server.send(200, "application/json", json);
}

void setup() {
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  digitalWrite(PIN_LED_RED, LOW);
  digitalWrite(PIN_LED_GREEN, LOW);
  digitalWrite(PIN_BUZZER, LOW);

  Serial.begin(115200);
  delay(250);
  Serial.println("Proximity Guard starting");
  us.begin();
  Serial.println("Ultrasonic sensor initialized; check Serial Monitor for cm values.");

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Joining workshop Wi-Fi");
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) {
    delay(300);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Dashboard: http://");
    Serial.println(WiFi.localIP());
    server.on("/", handleRoot);
    server.on("/status", handleStatus);
    server.begin();
  } else {
    Serial.println("Wi-Fi not connected. Sensor/LED/buzzer still run; check SSID and password.");
  }
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) server.handleClient();
  if (millis() - lastMeasure >= 250) {
    lastMeasure = millis();
    distanceCm = measureDistance();
    updateLED(distanceCm);
    updateBuzzer(distanceCm);
    Serial.print("Distance: ");
    Serial.print(distanceCm);
    Serial.println(" cm");
  }
}
