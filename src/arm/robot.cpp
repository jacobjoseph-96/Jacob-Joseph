// arm_robot: olives in, servo pulses out. See robot.hpp for the lines it reads and writes.
#include "robot.hpp"

int main(int argc, char** argv) {
    const bool realtime{argc == 2 && std::string{argv[1]} == "--realtime"};
    if (argc > 1 && !realtime) { return robot::fail(std::cout, "usage: arm_robot [--realtime]"); }
    return robot::run(std::cin, std::cout, realtime);
}
