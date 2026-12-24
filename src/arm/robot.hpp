// The robot program as a function, so that the tests can run it without starting a process.
// It reads olives as text lines and answers with the pulses for the servos, 50 times a second.
#pragma once

#include <chrono>
#include <cmath>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "arm.hpp"

namespace robot {

inline int fail(std::ostream& out, const std::string& text) {
    out << "error " << text << std::endl;
    return 1;
}

// The robot stands still between two frames, so sleeping here is all the timing it needs.
inline void pick(arm::Controller& controller, const std::vector<int>& numbers, std::ostream& out, bool realtime) {
    static const char* const kNames[]{"reach", "grip", "lift", "carry", "release", "follow", "look"};
    constexpr int kFrame{20};  // milliseconds, one servo period
    constexpr int kTicks{2};   // controller steps in one frame
    static_assert(arm::kTick * kTicks * 1000.0 == kFrame);

    const auto start{std::chrono::steady_clock::now()};
    int shownState{-1};
    int shownPicked{0};
    for (int time{0}; out; time += kFrame) {
        if (realtime) { std::this_thread::sleep_until(start + std::chrono::milliseconds{time}); }
        if (controller.next() > shownPicked) {
            out << "picked " << numbers[static_cast<std::size_t>(shownPicked)] << '\n';
            ++shownPicked;
        }
        const int state{static_cast<int>(controller.state())};
        if (state != shownState) { out << "state " << kNames[state] << '\n'; }
        shownState = state;
        out << "servo " << time;
        for (int motor{0}; motor < arm::kMotors; ++motor) { out << ' ' << std::lround(controller.pulse(motor)); }
        out << std::endl;
        if (controller.done()) { break; }
        for (int i{0}; i < kTicks; ++i) { controller.step(arm::kTick, false, {}); }
    }
    out << "done" << std::endl;
}

inline int run(std::istream& in, std::ostream& out, bool realtime) {
    arm::Controller controller{false};
    std::vector<int> numbers;  // which input line each accepted olive came from
    int seen{0};
    std::string line;
    while (std::getline(in, line)) {
        std::istringstream words{line};
        std::string command;
        std::string extra;
        words >> command;
        if (command == "olive") {
            double x{0.0};
            double y{0.0};
            double z{0.0};
            if (!(words >> x >> y >> z) || (words >> extra) || !std::isfinite(x + y + z)) {
                return fail(out, "olive needs three numbers");
            }
            if (controller.full()) {
                out << "skip " << seen << " list is full" << std::endl;
            } else if (controller.add(arm::fromCamera(x, y, z))) {
                numbers.push_back(seen);
                out << "ok " << seen << std::endl;
            } else {
                out << "skip " << seen << " out of reach" << std::endl;
            }
            ++seen;
        } else if (command == "pick" && !(words >> extra)) {
            pick(controller, numbers, out, realtime);
            return out ? 0 : 1;
        } else {
            return fail(out, "unknown command");
        }
    }
    return fail(out, "input ended before pick");
}

}  // namespace robot
