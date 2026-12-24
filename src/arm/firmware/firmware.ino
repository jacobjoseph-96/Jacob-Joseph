// Sketch for an Arduino with an ATmega328P (Uno, Nano). It reads the lines of arm_robot --realtime
// from the serial port and passes the five pulse widths to a PCA9685 servo board.
// It has only been compiled and tried against a simulated board. It has not been run on hardware.
#include <Wire.h>
#include <stdlib.h>
#include <string.h>

#include "pca9685.hpp"

const uint8_t kServos = 5;
const uint16_t kShortest = 500;
const uint16_t kLongest = 2500;
const uint16_t kMaxStep = 80;         // microseconds per frame, a little more than the controller ever asks for
const unsigned long kFrame = 20;      // milliseconds
const unsigned long kSilence = 200;   // milliseconds without a good line until the arm holds still

struct WireBus {
    bool write(uint8_t address, const uint8_t* bytes, uint8_t length) {
        Wire.beginTransmission(address);
        Wire.write(bytes, length);
        return Wire.endTransmission() == 0;
    }
    void wait(uint16_t microseconds) { delayMicroseconds(microseconds); }
};

WireBus bus;
Pca9685<WireBus> board(bus);

char line[64];
uint8_t used = 0;
bool tooLong = false;

uint16_t wanted[kServos];
uint16_t current[kServos];
bool started = false;  // no pulses, so no movement, before the first good line
unsigned long lastLine = 0;
unsigned long lastFrame = 0;

// "servo <time> <five pulses>". A line with anything wrong in it is ignored as a whole.
bool parse(const char* text, uint16_t* pulses) {
    if (strncmp(text, "servo ", 6) != 0) { return false; }
    text += 6;
    for (uint8_t i = 0; i < kServos + 1; ++i) {
        char* end;
        const long value = strtol(text, &end, 10);
        if (end == text || (*end != ' ' && *end != '\0')) { return false; }
        if (i > 0) {
            if (value < kShortest || value > kLongest) { return false; }
            pulses[i - 1] = (uint16_t)value;
        }
        text = end;
    }
    return *text == '\0';
}

void acceptLine() {
    uint16_t pulses[kServos];
    if (!parse(line, pulses)) { return; }
    memcpy(wanted, pulses, sizeof(wanted));
    if (!started) { memcpy(current, pulses, sizeof(current)); }
    started = true;
    lastLine = millis();
}

void readSerial() {
    while (Serial.available() > 0) {
        const char c = (char)Serial.read();
        if (c == '\n') {
            line[used] = '\0';
            if (!tooLong) { acceptLine(); }
            used = 0;
            tooLong = false;
        } else if (c != '\r') {
            if (used < sizeof(line) - 1) { line[used++] = c; } else { tooLong = true; }
        }
    }
}

uint16_t towards(uint16_t from, uint16_t to) {
    if (to > from + kMaxStep) { return from + kMaxStep; }
    if (from > to + kMaxStep) { return from - kMaxStep; }
    return to;
}

void setup() {
    Serial.begin(115200);
    Wire.begin();
    Wire.setClock(400000);
    pinMode(LED_BUILTIN, OUTPUT);
    if (!board.begin()) {
        digitalWrite(LED_BUILTIN, HIGH);  // light on: the servo board does not answer
        while (true) {}
    }
}

void loop() {
    readSerial();
    const unsigned long now = millis();
    if (now - lastFrame < kFrame) { return; }
    lastFrame = now;
    // After a silence nothing is written. The servo board repeats the last pulses, so the arm holds its position.
    if (!started || now - lastLine > kSilence) { return; }
    for (uint8_t i = 0; i < kServos; ++i) {
        current[i] = towards(current[i], wanted[i]);
        board.setPulse(i, current[i]);
    }
}
