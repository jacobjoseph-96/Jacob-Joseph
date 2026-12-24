#include "arm.hpp"

#include <gtest/gtest.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <numbers>
#include <random>
#include <sstream>
#include <vector>

#include "firmware/pca9685.hpp"
#include "robot.hpp"

using namespace arm;

namespace {
constexpr double kInfinite{std::numeric_limits<double>::infinity()};
constexpr double kNotANumber{std::numeric_limits<double>::quiet_NaN()};

struct Seen { double x; double y; double z; };

// Where the left camera sees an olive that hangs at r and Y (mm) with the base turned by `degrees`.
// Written with the numbers of the specification, to check the general formula in arm.hpp against them.
Seen seen(double r, double height, double degrees) {
    const double yaw{degrees * std::numbers::pi / 180.0};
    return {(r * std::sin(yaw)) + 25.0, 315.0 - height, (r * std::cos(yaw)) - 45.0};
}

const std::vector<Seen> kScene{seen(245, 305, -12), seen(275, 362, 2), seen(305, 265, -4), seen(355, 317, 8),
                               seen(405, 257, 12)};

Controller withScene(bool loop) {
    Controller c{loop};
    for (const Seen& s : kScene) { EXPECT_TRUE(c.add(fromCamera(s.x, s.y, s.z))); }
    return c;
}

// The smallest distance in microseconds between any pulse and the end of its servo's travel.
// Uses the pulse before limiting, so it is negative when a servo would saturate.
double margin(const Controller& c) {
    double least{1e9};
    for (int m{0}; m < kMotors; ++m) {
        const double pulse{kServos[m].unlimited(c.angle(m))};
        least = std::min({least, pulse - kServos[m].shortest, kServos[m].longest - pulse});
    }
    return least;
}

// Tip position in millimetres, base frame.
Seen tipOf(double yaw, const Joints& q) {
    const Point p{forward(q, {})};
    return {p.x * std::cos(yaw) * kMillimetres, p.y * kMillimetres, p.x * std::sin(yaw) * kMillimetres};
}
double between(Seen a, Seen b) { return std::hypot(a.x - b.x, a.y - b.y, a.z - b.z); }

struct FakeBus {
    std::vector<std::vector<int>> sent;  // address first, then the bytes. A wait is {-1, microseconds}.
    bool write(std::uint8_t address, const std::uint8_t* bytes, std::uint8_t length) {
        sent.push_back({address});
        for (int i{0}; i < length; ++i) { sent.back().push_back(bytes[i]); }
        return true;
    }
    void wait(std::uint16_t microseconds) { sent.push_back({-1, microseconds}); }
};

// The chip has steps of 4.88 us, about 0.44 degrees. How far does that move the tip, in millimetres?
double roundingError(const Controller& c) {
    double real[kMotors];
    for (int m{0}; m < kMotors; ++m) {
        const auto sent{static_cast<std::uint16_t>(std::lround(c.pulse(m)))};
        real[m] = kServos[m].angle(Pca9685<FakeBus>::counts(sent) * 4.88);
    }
    return between(tipOf(c.yaw(), c.joints()), tipOf(real[kBase], {real[kShoulder], real[kElbow], real[kWrist]}));
}

std::string talk(const std::string& input, int expectedExit) {
    std::istringstream in{input};
    std::ostringstream out;
    EXPECT_EQ(robot::run(in, out, false), expectedExit);
    return out.str();
}
}  // namespace

static_assert(arm::abs(arm::sin(kPi / 6.0) - 0.5) < 1e-9, "the maths also runs at compile time");

TEST(Maths, AgreesWithTheStandardLibrary) {
    for (double a{-6.0}; a <= 6.0; a += 0.01) {
        EXPECT_NEAR(arm::sin(a), std::sin(a), 1e-9);
        EXPECT_NEAR(arm::cos(a), std::cos(a), 1e-9);
        EXPECT_NEAR(arm::atan2(std::sin(a), std::cos(a)), std::atan2(std::sin(a), std::cos(a)), 1e-9);
        EXPECT_NEAR(arm::sqrt(a * a), std::fabs(a), 1e-9);
    }
}

TEST(Kinematics, InverseAndForwardAgreeForEveryReachableTarget) {
    const Geometry g{};
    int checked{0};
    for (double x{-1.6}; x <= 1.6; x += 0.05) {
        for (double y{-0.4}; y <= 1.7; y += 0.05) {
            for (const double heading : {-kPi / 2.0, 0.0, 0.9, 2.5}) {
                const double r{std::hypot(x - (g.tool * std::cos(heading)), y - (g.tool * std::sin(heading)))};
                if (r > 1.85 || r < 0.17) { continue; }
                const Point p{forward(inverse({x, y}, heading, g), g)};
                ASSERT_NEAR(p.x, x, 1e-6);
                ASSERT_NEAR(p.y, y, 1e-6);
                ++checked;
            }
        }
    }
    EXPECT_GT(checked, 5000);
}

TEST(Kinematics, ATargetOutOfReachStretchesTheArmTowardsIt) {
    const Point p{forward(inverse({9.0, 9.0}, kPi / 4.0, {}), {})};
    EXPECT_NEAR(std::atan2(p.y, p.x), kPi / 4.0, 0.05);
    EXPECT_NEAR(std::hypot(p.x, p.y), 2.2, 0.01);
}

TEST(Camera, TransformMatchesTheSpecification) {
    for (double x{-200.0}; x <= 200.0; x += 50.0) {
        for (double y{-150.0}; y <= 150.0; y += 50.0) {
            for (double z{100.0}; z <= 500.0; z += 50.0) {
                const Olive o{fromCamera(x, y, z)};
                const double r{o.at.x * kMillimetres};
                EXPECT_NEAR(r * std::cos(o.yaw), 45.0 + z, 0.01);
                EXPECT_NEAR(o.at.y * kMillimetres, 315.0 - y, 0.01);
                EXPECT_NEAR(r * std::sin(o.yaw), x - 25.0, 0.01);
            }
        }
    }
}

TEST(Axis, NeverExceedsItsSpeedAndAccelerationLimits) {
    Axis axis{0.0, 2.0, 10.0};
    double last{0.0};
    for (int i{0}; i < 1000; ++i) {
        axis.step(i < 300 ? 3.0 : -2.0, kTick);
        EXPECT_LE(std::fabs(axis.speed()), 2.0 + 1e-9);
        EXPECT_LE(std::fabs(axis.speed() - last), (10.0 * kTick) + 1e-9);
        last = axis.speed();
    }
    EXPECT_NEAR(axis.position(), -2.0, 1e-3);
}

TEST(Servo, MapsAnglesToPulsesAndBack) {
    const Servo turned{0.0, -1.0};
    EXPECT_NEAR(turned.pulse(0.0), 1500.0, 1e-9);
    EXPECT_NEAR(turned.pulse(kPi / 4.0), 1000.0, 1e-9);
    for (const Servo& servo : kServos) {
        EXPECT_NEAR(servo.pulse(servo.centre), 1500.0, 1e-9);
        for (double a{-1.5}; a <= 1.5; a += 0.1) {
            EXPECT_NEAR(servo.angle(servo.pulse(servo.centre + a)), servo.centre + a, 1e-9);
        }
    }
}

TEST(Servo, NeverLeavesItsLimits) {
    for (const Servo& servo : kServos) {
        for (const double angle : {-100.0, 100.0, -kInfinite, kInfinite, kNotANumber}) {
            EXPECT_GE(servo.pulse(angle), 500.0);
            EXPECT_LE(servo.pulse(angle), 2500.0);
            EXPECT_FALSE(servo.reaches(angle));
        }
    }
}

TEST(Controller, PicksAllOlivesAndStopsInTheLookPose) {
    Controller c{withScene(false)};
    int ticks{0};
    double least{1e9};
    double low[kMotors];
    double high[kMotors];
    std::fill_n(low, kMotors, 1e9);
    std::fill_n(high, kMotors, -1e9);
    for (; !c.done() && ticks < 6000; ++ticks) {
        const int before{c.next()};
        const bool held{c.holding()};
        c.step(kTick, false, {});
        least = std::min(least, margin(c));
        for (int m{0}; m < kMotors; ++m) {
            low[m] = std::min(low[m], c.angle(m));
            high[m] = std::max(high[m], c.angle(m));
        }
        if (c.holding() && !held) {  // the gripper has just closed: is the olive really there?
            const Seen& s{kScene[static_cast<std::size_t>(before)]};
            EXPECT_LT(between(tipOf(c.yaw(), c.joints()), {45.0 + s.z, 315.0 - s.y, s.x - 25.0}), 1.0);
        }
    }
    EXPECT_EQ(c.next(), 5);
    EXPECT_TRUE(c.done());
    EXPECT_GT(least, 100.0);  // microseconds left before any servo reaches its end
    std::cout << "picking takes " << ticks * kTick << " s, margin " << least << " us\n";
    for (int m{0}; m < kMotors; ++m) {
        std::cout << "motor " << m << ": " << low[m] * 180.0 / kPi << " to " << high[m] * 180.0 / kPi << " degrees, "
                  << kServos[m].pulse(low[m]) << " to " << kServos[m].pulse(high[m]) << " us\n";
    }
}

TEST(Controller, StartsAgainWhenLooping) {
    Controller c{withScene(true)};
    int rounds{0};
    int before{0};
    for (int i{0}; i < 9000; ++i) {
        c.step(kTick, false, {});
        if (before == 5 && c.next() == 0) {
            ++rounds;
            EXPECT_EQ(c.state(), State::Look);
        }
        before = c.next();
    }
    EXPECT_GE(rounds, 2);
}

TEST(Controller, StaysInTheLookPoseWithoutOlives) {
    Controller c{true};
    for (int i{0}; i < 1000; ++i) { c.step(kTick, false, {}); }
    EXPECT_EQ(c.state(), State::Look);
    EXPECT_LT(distance(c.tip(), kLook.tip), 1e-6);
}

TEST(Controller, FollowsTheCursorInFrontOfItself) {
    Controller c{true};
    for (const Point p : {Point{1.2, 0.9}, Point{0.6, 1.5}, Point{1.6, 0.6}}) {
        for (int i{0}; i < 240; ++i) { c.step(kTick, true, p); }
        EXPECT_LT(distance(c.tip(), p), 0.02);
        EXPECT_EQ(c.state(), State::Follow);
    }
    for (int i{0}; i < 240; ++i) { c.step(kTick, true, {-1.1, 1.0}); }
    EXPECT_LT(distance(c.tip(), {0.5, 1.0}), 0.02);
}

TEST(Controller, KeepsTheOliveWhenAVisitorInterrupts) {
    Controller c{withScene(true)};
    while (!c.holding()) { c.step(kTick, false, {}); }
    for (int i{0}; i < 200; ++i) { c.step(kTick, true, {0.5, 1.4}); }
    EXPECT_TRUE(c.holding());
    c.step(kTick, false, {});
    EXPECT_EQ(c.state(), State::Carry);
}

TEST(Controller, FollowingAnyCursorNeverSaturatesAServo) {
    std::mt19937 random{1};
    std::uniform_real_distribution<double> place{-3.0, 3.0};
    Controller c{withScene(true)};
    double least{1e9};
    for (int i{0}; i < 5000; ++i) {
        const Point p{i % 50 == 0 ? kNotANumber : place(random), place(random)};
        const bool manual{i % 7 != 0};
        for (int k{0}; k < 5 + (i % 60); ++k) {
            c.step(kTick, manual, p);
            least = std::min(least, margin(c));
        }
    }
    // And standing still everywhere in the area, not only on the way through it
    for (double x{0.5}; x <= 1.9; x += 0.02) {
        for (double y{0.2}; y <= 1.7; y += 0.02) {
            const Joints q{inverse({x, y}, arm::atan2(y - 0.5, x), {})};
            for (const auto& [motor, angle] : {std::pair{kShoulder, q.shoulder}, {kElbow, q.elbow}, {kWrist, q.wrist}}) {
                const double pulse{kServos[motor].unlimited(angle)};
                least = std::min({least, pulse - 500.0, 2500.0 - pulse});
            }
        }
    }
    EXPECT_GT(least, 40.0);
    std::cout << "margin while following " << least << " us\n";
}

TEST(Controller, EveryOliveItAcceptsIsPickedWithoutSaturating) {
    std::mt19937 random{2};
    std::uniform_real_distribution<double> side{-400.0, 400.0};
    std::uniform_real_distribution<double> depth{0.0, 500.0};
    int accepted{0};
    double least{1e9};
    double rounding{0.0};
    for (int i{0}; i < 2000; ++i) {
        Controller c{false};
        if (!c.add(fromCamera(side(random), side(random), depth(random)))) { continue; }
        ++accepted;
        for (int k{0}; k < 2000 && !c.done(); ++k) {
            c.step(kTick, false, {});
            least = std::min(least, margin(c));
            rounding = std::max(rounding, roundingError(c));
        }
        ASSERT_TRUE(c.done());
        ASSERT_EQ(c.next(), 1);
    }
    EXPECT_GT(accepted, 200);
    EXPECT_GT(least, 0.0);
    EXPECT_LT(rounding, 5.0);
    std::cout << accepted << " of 2000 random olives accepted, margin " << least << " us, rounding " << rounding
              << " mm\n";
}

TEST(Controller, RefusesWhatItCannotReachOrStore) {
    Controller c{false};
    EXPECT_FALSE(c.add(fromCamera(0.0, 0.0, 900.0)));               // too far
    EXPECT_FALSE(c.add(fromCamera(25.0, 0.0, -300.0)));             // behind the arm
    EXPECT_FALSE(c.add(fromCamera(25.0, 400.0, 200.0)));            // below the crate
    EXPECT_FALSE(c.add(fromCamera(kNotANumber, 0.0, 200.0)));
    EXPECT_FALSE(c.add(fromCamera(0.0, kInfinite, 200.0)));
    EXPECT_FALSE(c.add(fromCamera(1e300, 0.0, 200.0)));
    EXPECT_TRUE(c.done());
    for (int i{0}; i < kMaxOlives; ++i) { EXPECT_TRUE(c.add(fromCamera(25.0, 0.0, 250.0))); }
    EXPECT_FALSE(c.add(fromCamera(25.0, 0.0, 250.0)));
    c.clear();
    EXPECT_TRUE(c.add(fromCamera(25.0, 0.0, 250.0)));
}

TEST(Pca9685Driver, SendsTheBytesFromTheDataSheet) {
    FakeBus bus;
    Pca9685<FakeBus> board{bus};
    EXPECT_TRUE(board.begin());
    EXPECT_TRUE(board.setPulse(0, 1500));  // 1500 / 4.88 = 307.4, 307 = 0x133
    EXPECT_TRUE(board.setPulse(4, 2500));  // 2500 / 4.88 = 512.3, 512 = 0x200
    EXPECT_FALSE(board.setPulse(16, 1500));
    const std::vector<std::vector<int>> expected{
        {0x40, 0x00, 0x30},                          // sleep, auto increment
        {0x40, 0xFE, 121},                           // 50 Hz
        {0x40, 0x00, 0x20},                          // wake up
        {-1, 500},                                   // the oscillator starts
        {0x40, 0x06, 0x00, 0x00, 0x33, 0x01},        // channel 0
        {0x40, 0x16, 0x00, 0x00, 0x00, 0x02},        // channel 4
    };
    EXPECT_EQ(bus.sent, expected);
}

TEST(Pca9685Driver, RoundsToTheNearestCount) {
    for (std::uint16_t us{0}; us <= 19980; ++us) {
        EXPECT_NEAR(Pca9685<FakeBus>::counts(us) * 4.88, us, 2.4401) << us;
    }
    EXPECT_EQ(Pca9685<FakeBus>::counts(65535), 4095);
}

TEST(Pca9685Driver, RoundingMovesTheTipOnlyALittle) {
    Controller c{withScene(false)};
    double worst{0.0};
    double worstGrip{0.0};
    while (!c.done()) {
        c.step(kTick, false, {});
        worst = std::max(worst, roundingError(c));
        if (c.state() == State::Grip) { worstGrip = std::max(worstGrip, roundingError(c)); }
    }
    EXPECT_LT(worst, 3.0);
    EXPECT_LT(worstGrip, 2.5);
    std::cout << "largest tip error from rounding " << worst << " mm, while gripping " << worstGrip << " mm\n";
}

TEST(Robot, PicksTheSceneAndSaysSo) {
    std::ostringstream input;
    input << "olive 0 0 900\n";  // number 0 is out of reach, so the others keep their own numbers
    for (const Seen& s : kScene) { input << "olive " << s.x << ' ' << s.y << ' ' << s.z << '\n'; }
    input << "pick\n";
    std::istringstream lines{talk(input.str(), 0)};
    std::string line;
    std::vector<std::string> events;
    long nextTime{0};
    while (std::getline(lines, line)) {
        std::istringstream words{line};
        std::string word;
        words >> word;
        if (word != "servo") { events.push_back(line); continue; }
        long time{-1};
        words >> time;
        EXPECT_EQ(time, nextTime);
        nextTime += 20;
        for (int m{0}; m < kMotors; ++m) {
            int pulse{0};
            EXPECT_TRUE(words >> pulse);
            EXPECT_GE(pulse, 500);
            EXPECT_LE(pulse, 2500);
        }
        EXPECT_FALSE(words >> word);
    }
    std::vector<std::string> expected{"skip 0 out of reach", "ok 1", "ok 2", "ok 3", "ok 4", "ok 5", "state look"};
    for (int i{1}; i <= 5; ++i) {
        for (const char* name : {"reach", "grip", "lift", "carry", "release"}) {
            expected.push_back(std::string{"state "} + name);
        }
        expected.push_back("picked " + std::to_string(i));
    }
    expected.insert(expected.end(), {"state look", "done"});
    EXPECT_EQ(events, expected);
}

TEST(Robot, StopsAtBadInput) {
    for (const char* bad : {"olive 1 2\npick\n", "olive 1 2 3 4\n", "olive 1 2 x\n", "olive nan 2 3\n", "olive 1e999 2 3\n",
                            "olive 1 2 3mm\n", "olives 1 2 3\n", "pick now\n", "\n", "", "olive 25 0 250\n"}) {
        const std::string answer{talk(bad, 1)};
        EXPECT_NE(answer.find("error "), std::string::npos) << bad;
        EXPECT_EQ(answer.find("servo"), std::string::npos) << bad;
    }
    EXPECT_NE(talk("pick\n", 0).find("done"), std::string::npos);
}
