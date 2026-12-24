// Turns joint angles into the pulse widths that hobby servo motors understand, and back.
#pragma once

#include "maths.hpp"

namespace arm {

// A hobby servo gets one pulse every 20 ms. The width of the pulse is the wanted angle:
// 500 us is one end, 2500 us the other end, 180 degrees apart.
struct Servo {
    double centre{0.0};     // joint angle in the middle of the servo's travel
    double direction{1.0};  // -1 when the servo is mounted the other way round
    double perRadian{2000.0 / kPi};
    double shortest{500.0};
    double longest{2500.0};

    constexpr double unlimited(double angle) const {
        return ((shortest + longest) / 2.0) + (direction * perRadian * (angle - centre));
    }
    constexpr double pulse(double angle) const { return clamp(unlimited(angle), shortest, longest); }
    constexpr double angle(double pulse) const {
        return centre + ((pulse - ((shortest + longest) / 2.0)) / (direction * perRadian));
    }
    // Keeps 5 us spare at both ends, because a moving joint may overshoot its goal by a hair.
    constexpr bool reaches(double angle) const {
        return unlimited(angle) >= shortest + 5.0 && unlimited(angle) <= longest - 5.0;
    }
};

enum Motor : int { kBase = 0, kShoulder = 1, kElbow = 2, kWrist = 3, kGrip = 4, kMotors = 5 };

// The centre of each servo sits near the middle of the angles its joint needs.
// The gripper closes over one radian, so its position from 0 to 1 is already an angle.
inline constexpr Servo kServos[kMotors]{
    {0.0, -1.0},        // base: positive yaw is to the right, longer pulses turn left
    {kPi / 2.0, 1.0},   // shoulder: upper arm straight up
    {-kPi / 2.0, 1.0},  // elbow: right angle
    {0.0, 1.0},         // wrist: tool in line with the forearm
    {0.5, 1.0},         // gripper: half open
};

}  // namespace arm
