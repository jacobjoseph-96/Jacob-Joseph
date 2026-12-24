// The browser's door to the controller. Compiled to WebAssembly without any runtime.
#include "arm.hpp"

namespace {
constinit arm::Controller controllers[2]{arm::Controller{true}, arm::Controller{true}};  // opening scene and code section
double output[14]{};
}  // namespace

extern "C" {
__attribute__((export_name("output"))) const double* outputAddress() { return &output[0]; }

__attribute__((export_name("clear"))) void clear(int which) { controllers[which & 1].clear(); }

// The point is in millimetres as the left camera sees it. Returns 0 if the arm cannot pick it.
__attribute__((export_name("olive"))) int olive(int which, double x, double y, double z) {
    return controllers[which & 1].add(arm::fromCamera(x, y, z)) ? 1 : 0;
}

__attribute__((export_name("step"))) void step(int which, int ticks, int manual, double x, double y) {
    arm::Controller& c{controllers[which & 1]};
    for (int i{0}; i < ticks; ++i) { c.step(arm::kTick, manual != 0, {x, y}); }
    const arm::Joints q{c.joints()};
    output[0] = q.shoulder;
    output[1] = q.elbow;
    output[2] = q.wrist;
    output[3] = c.grip();
    output[4] = static_cast<double>(static_cast<int>(c.state()));
    output[5] = c.holding() ? 1.0 : 0.0;
    output[6] = static_cast<double>(c.next());
    output[7] = c.fastest();
    output[8] = c.yaw();
    for (int motor{0}; motor < arm::kMotors; ++motor) { output[9 + motor] = c.pulse(motor); }
}
}
