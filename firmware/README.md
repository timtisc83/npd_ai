# Firmware setup

1. Install Arduino IDE and the Arduino ESP32 board package.
2. Install the Soldered Ultrasonic Distance Sensor easyC library. The sketch uses `Ultrasonic-distance-sensor-easyC-SOLDERED.h`, `Ultrasonic_Sensor`, `begin()`, `takeMeasure()`, then `getDistance()` after a short delay. The library returns centimeters.
3. Edit the Wi-Fi placeholders in the sketch. Do not commit real workshop credentials.
4. Select Arduino Nano ESP32 in Arduino IDE, connect the board over USB, choose its port, compile, and upload.
5. Open Serial Monitor at 115200 baud. Verify distance readings before integrating the LED and buzzer behavior.
6. If Wi-Fi connects, open the dashboard URL printed in Serial Monitor from a device on the same workshop Wi-Fi.

The workshop prototype requires a physical board. The dashboard is served by the board; firmware is uploaded over USB in this version. Check the actual kit module polarity and wiring before powering the circuit.

## Workshop phase gating

Later-stage requirements are revealed in the workshop app at the appropriate phase. Do not inspect or disclose later-stage materials before the facilitator reveals them. Keep the core distance-warning function stable when integrating any optional behavior.
