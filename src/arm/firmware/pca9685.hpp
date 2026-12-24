// Driver for the PCA9685, a chip that makes 16 servo signals from commands on an I2C bus.
// Register addresses and formulas are from the NXP data sheet, revision 4.
// Plain C++11, because the Arduino compiler for small boards does not always know more.
// It lives next to the sketch because the Arduino build only sees files in the sketch's folder.
#pragma once

#include <stdint.h>

// Bus needs two functions:
//   bool write(uint8_t address, const uint8_t* bytes, uint8_t length);
//   void wait(uint16_t microseconds);
template <typename Bus>
class Pca9685 {
public:
    static constexpr uint8_t kMode1 = 0x00;
    static constexpr uint8_t kFirstChannel = 0x06;  // four registers for each channel
    static constexpr uint8_t kPrescale = 0xFE;
    static constexpr uint8_t kSleep = 0x10;
    static constexpr uint8_t kAutoIncrement = 0x20;

    // The chip counts to 4096 in every period. Its 25 MHz clock is divided to get 50 periods a second:
    // 25000000 / (4096 * 50) = 122.07. The register wants one less than the divider.
    static constexpr uint8_t kDivider = 122;

    explicit Pca9685(Bus& bus, uint8_t address = 0x40) : bus_(bus), address_(address) {}

    // The clock divider can only be changed while the chip sleeps.
    bool begin() {
        const bool ok = writeRegister(kMode1, kSleep | kAutoIncrement) &&
                        writeRegister(kPrescale, kDivider - 1) &&
                        writeRegister(kMode1, kAutoIncrement);
        bus_.wait(500);  // the oscillator needs this long to start
        return ok;
    }

    // The output goes high at count 0 and low at the count that gives the wanted width.
    bool setPulse(uint8_t channel, uint16_t microseconds) {
        if (channel > 15) { return false; }
        const uint16_t off = counts(microseconds);
        const uint8_t bytes[5] = {static_cast<uint8_t>(kFirstChannel + (4 * channel)), 0, 0,
                                  static_cast<uint8_t>(off & 0xFF), static_cast<uint8_t>(off >> 8)};
        return bus_.write(address_, bytes, 5);
    }

    // One count takes 122 / 25 = 4.88 microseconds. Rounds to the nearest count.
    static constexpr uint16_t counts(uint16_t microseconds) {
        return microseconds > 19980
                   ? 4095
                   : static_cast<uint16_t>(((static_cast<uint32_t>(microseconds) * 25) + (kDivider / 2)) / kDivider);
    }

private:
    bool writeRegister(uint8_t reg, uint8_t value) {
        const uint8_t bytes[2] = {reg, value};
        return bus_.write(address_, bytes, 2);
    }

    Bus& bus_;
    uint8_t address_;
};
