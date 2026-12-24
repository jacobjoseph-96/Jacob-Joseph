// The few maths functions the controller needs, without the standard library.
#pragma once

namespace arm {

inline constexpr double kPi{3.14159265358979323846};

// Written so that a value that is not a number gives the lower limit.
constexpr double clamp(double v, double lo, double hi) { return v > lo ? (v < hi ? v : hi) : lo; }
constexpr double abs(double v) { return v < 0.0 ? -v : v; }

constexpr double wrap(double a) {
    while (a > kPi) { a -= 2.0 * kPi; }
    while (a <= -kPi) { a += 2.0 * kPi; }
    return a;
}

constexpr double sqrt(double v) {
    if (v <= 0.0) { return 0.0; }
    double r{v > 1.0 ? v : 1.0};
    for (int i{0}; i < 40; ++i) { r = 0.5 * (r + (v / r)); }
    return r;
}

constexpr double sin(double a) {
    a = wrap(a);
    if (a > kPi / 2.0) { a = kPi - a; }
    if (a < -kPi / 2.0) { a = -kPi - a; }
    double term{a};
    double sum{a};
    for (int n{1}; n <= 8; ++n) {
        term *= -(a * a) / ((2.0 * n) * ((2.0 * n) + 1.0));
        sum += term;
    }
    return sum;
}
constexpr double cos(double a) { return sin(a + (kPi / 2.0)); }

constexpr double atan(double v) {
    if (v < 0.0) { return -atan(-v); }
    if (v > 1.0) { return (kPi / 2.0) - atan(1.0 / v); }
    v = v / (1.0 + sqrt(1.0 + (v * v)));  // half the angle, so the series converges fast
    double power{v};
    double sum{v};
    for (int n{1}; n <= 20; ++n) {
        power *= -(v * v);
        sum += power / ((2.0 * n) + 1.0);
    }
    return 2.0 * sum;
}
constexpr double atan2(double y, double x) {
    if (x == 0.0) { return y == 0.0 ? 0.0 : (y > 0.0 ? kPi / 2.0 : -kPi / 2.0); }
    const double a{atan(y / x)};
    return x > 0.0 ? a : (y >= 0.0 ? a + kPi : a - kPi);
}

struct Point { double x{0.0}; double y{0.0}; };

constexpr double distance(Point a, Point b) {
    return sqrt(((a.x - b.x) * (a.x - b.x)) + ((a.y - b.y) * (a.y - b.y)));
}

}  // namespace arm
