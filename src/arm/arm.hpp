// Control code for a robot arm with a turning base, three joints and a gripper that picks olives.
// Written the way embedded code is written: no heap, no exceptions, no standard library calls.
// Lengths are in upper-arm lengths, angles in radians, time in seconds. y points up.
// The base turns the plane in which the other three joints move. In that plane x points forward.
#pragma once

#include "maths.hpp"
#include "servo.hpp"

namespace arm {

inline constexpr double kTick{1.0 / 100.0};    // time between two controller steps
inline constexpr double kMillimetres{250.0};  // length of the upper arm

struct Joints { double shoulder{0.0}; double elbow{0.0}; double wrist{0.0}; };
struct Geometry { double upper{1.0}; double fore{0.86}; double tool{0.34}; };

// Where is the tool tip for these joint angles?
constexpr Point forward(const Joints& q, const Geometry& g) {
    const double a{q.shoulder};
    const double b{a + q.elbow};
    const double c{b + q.wrist};
    return {(g.upper * cos(a)) + (g.fore * cos(b)) + (g.tool * cos(c)),
            (g.upper * sin(a)) + (g.fore * sin(b)) + (g.tool * sin(c))};
}

// Which joint angles bring the tool tip to `target`, with the tool pointing along `heading`?
// The elbow always points up. A target out of reach gives the closest pose in its direction.
constexpr Joints inverse(Point target, double heading, const Geometry& g) {
    const Point wrist{target.x - (g.tool * cos(heading)), target.y - (g.tool * sin(heading))};
    const double reach{clamp(distance({}, wrist), abs(g.upper - g.fore) + 0.02, g.upper + g.fore - 0.002)};
    const double c{((reach * reach) - (g.upper * g.upper) - (g.fore * g.fore)) / (2.0 * g.upper * g.fore)};
    const double s{-sqrt(1.0 - (c * c))};
    const double elbow{atan2(s, c)};
    const double shoulder{wrap(atan2(wrist.y, wrist.x) - atan2(g.fore * s, g.upper + (g.fore * c)))};
    return {shoulder, elbow, wrap(heading - shoulder - elbow)};
}

// What the arm should do: turn the base to `yaw` and bring the tool tip to `tip`.
struct Goal { double yaw{0.0}; Point tip{}; double heading{0.0}; };

// The pose in which the cameras take their pictures.
inline constexpr Goal kLook{0.0, {0.42, 1.10}, 0.0};
inline constexpr Joints kLookJoints{inverse(kLook.tip, kLook.heading, Geometry{})};

// An olive as the arm sees it: turn the base by `yaw`, then the olive is at `at` in the arm's plane.
struct Olive { double yaw{0.0}; Point at{}; };

// The two cameras sit on the tool. Their middle is this far from the wrist, along the tool and above it.
inline constexpr Point kRig{0.10, 0.16};
inline constexpr double kLeftCamera{-0.10};  // the left camera is half the baseline (25 mm) to the left

// A point seen by the left camera in the look pose: x right, y down, z forward, in millimetres.
constexpr Olive fromCamera(double x, double y, double z) {
    const Geometry g{};
    const double heading{kLookJoints.shoulder + kLookJoints.elbow + kLookJoints.wrist};
    const Point tip{forward(kLookJoints, g)};
    const double along{(z / kMillimetres) + kRig.x - g.tool};  // measured from the tool tip
    const double above{kRig.y - (y / kMillimetres)};
    const double ahead{tip.x + (along * cos(heading)) - (above * sin(heading))};
    const double height{tip.y + (along * sin(heading)) + (above * cos(heading))};
    const double side{(x / kMillimetres) + kLeftCamera};
    return {kLook.yaw + atan2(side, ahead), {distance({}, {ahead, side}), height}};
}

// The arm works only in this area in front of itself. Here every joint stays inside its servo's travel.
constexpr Point intoArea(Point p) { return {clamp(p.x, 0.5, 1.9), clamp(p.y, 0.2, 1.7)}; }

constexpr bool reachable(const Goal& goal) {
    const Geometry g{};
    const Joints q{inverse(goal.tip, goal.heading, g)};
    return distance(forward(q, g), goal.tip) < 1e-6 && kServos[kBase].reaches(goal.yaw) &&
           kServos[kShoulder].reaches(q.shoulder) && kServos[kElbow].reaches(q.elbow) &&
           kServos[kWrist].reaches(q.wrist);
}

// One joint: moves to its goal without exceeding its speed or acceleration limit.
class Axis {
public:
    constexpr Axis(double start, double maxSpeed, double maxAcceleration)
        : position_{start}, maxSpeed_{maxSpeed}, maxAcceleration_{maxAcceleration} {}

    constexpr void step(double goal, double dt) {
        const double error{goal - position_};
        // The highest speed from which the joint can still stop in time.
        double wanted{sqrt(1.6 * maxAcceleration_ * abs(error))};
        wanted = clamp(wanted, 0.0, maxSpeed_);
        wanted = clamp(wanted, 0.0, abs(error) / dt);
        if (error < 0.0) { wanted = -wanted; }
        const double change{maxAcceleration_ * dt};
        speed_ += clamp(wanted - speed_, -change, change);
        position_ += speed_ * dt;
    }
    constexpr double position() const { return position_; }
    constexpr double speed() const { return speed_; }

private:
    double position_;
    double speed_{0.0};
    double maxSpeed_;
    double maxAcceleration_;
};

enum class State : int { Reach = 0, Grip = 1, Lift = 2, Carry = 3, Release = 4, Follow = 5, Look = 6 };

inline constexpr int kMaxOlives{8};
inline constexpr Point kCrate{0.95, 0.24};

class Controller {
public:
    static constexpr double kMaxSpeed{3.4};
    static constexpr double kMaxAcceleration{16.0};
    static constexpr double kPickHeading{0.7};  // the tool points up by 40 degrees, towards the branch

    // With `loop` the arm starts again when all olives are picked, without it the arm stops.
    constexpr explicit Controller(bool loop) : loop_{loop} {}

    // Forgets all olives. The arm moves back to the look pose.
    constexpr void clear() {
        count_ = 0;
        next_ = 0;
        holding_ = false;
        enter(State::Look);
    }

    // Returns false when the list is full or the arm cannot get there.
    constexpr bool add(const Olive& olive) {
        const bool inside{distance(intoArea(olive.at), olive.at) < 1e-9};
        if (full() || !inside || !reachable(reachFor(olive)) || !reachable(liftFor(olive))) { return false; }
        olives_[count_] = olive;
        ++count_;
        return true;
    }

    // Call once per tick. In manual mode the arm follows `cursor`, otherwise it picks olives.
    constexpr void step(double dt, bool manual, Point cursor) {
        if (manual) {
            state_ = State::Follow;
        } else if (state_ == State::Follow) {
            enter(holding_ ? State::Carry : (next_ < count_ ? State::Reach : State::Look));
        }
        timer_ += dt;
        const Goal target{goal(cursor)};
        const Joints q{inverse(target.tip, target.heading, geometry_)};
        base_.step(target.yaw, dt);
        shoulder_.step(q.shoulder, dt);
        elbow_.step(q.elbow, dt);
        wrist_.step(q.wrist, dt);
        const bool closed{state_ == State::Grip || holding_};
        grip_ += clamp((closed ? 1.0 : 0.0) - grip_, -6.0 * dt, 6.0 * dt);
        sequence(arrived(target));
    }

    constexpr double yaw() const { return base_.position(); }
    constexpr Joints joints() const { return {shoulder_.position(), elbow_.position(), wrist_.position()}; }
    constexpr Point tip() const { return forward(joints(), geometry_); }
    constexpr double grip() const { return grip_; }
    constexpr State state() const { return state_; }
    constexpr bool holding() const { return holding_; }
    constexpr int next() const { return next_; }
    constexpr bool full() const { return count_ == kMaxOlives; }
    // Everything is picked and the arm is back in the look pose.
    constexpr bool done() const { return state_ == State::Look && next_ == count_ && arrived(kLook); }

    constexpr double angle(int motor) const {
        switch (motor) {
            case kBase: return yaw();
            case kShoulder: return shoulder_.position();
            case kElbow: return elbow_.position();
            case kWrist: return wrist_.position();
            default: return grip_;
        }
    }
    // Pulse width in microseconds for one of the five servos.
    constexpr double pulse(int motor) const { return kServos[motor].pulse(angle(motor)); }

    constexpr double fastest() const {
        double most{0.0};
        const Axis* const axes[]{&base_, &shoulder_, &elbow_, &wrist_};
        for (const Axis* axis : axes) {
            if (abs(axis->speed()) > most) { most = abs(axis->speed()); }
        }
        return most;
    }

private:
    static constexpr Goal reachFor(const Olive& o) { return {o.yaw, o.at, kPickHeading}; }
    static constexpr Goal liftFor(const Olive& o) { return {o.yaw, {o.at.x - 0.12, o.at.y - 0.25}, kPickHeading}; }

    constexpr Goal goal(Point cursor) const {
        switch (state_) {
            case State::Follow: {
                const Point p{intoArea(cursor)};
                return {0.0, p, atan2(p.y - 0.5, p.x)};
            }
            case State::Reach:
            case State::Grip: return reachFor(olives_[next_]);
            case State::Lift: return liftFor(olives_[next_]);
            case State::Carry:
            case State::Release: return {0.0, {kCrate.x, kCrate.y + 0.2}, -kPi / 2.0};
            default: return kLook;
        }
    }
    constexpr bool arrived(const Goal& target) const {
        return distance(tip(), target.tip) < 0.02 && abs(yaw() - target.yaw) < 0.01 && fastest() < 0.3;
    }
    constexpr void enter(State s) { state_ = s; timer_ = 0.0; }
    constexpr void sequence(bool there) {
        switch (state_) {
            case State::Look:
                if (loop_ && next_ == count_) { next_ = 0; }
                if (next_ < count_ && there && timer_ > 0.5) { enter(State::Reach); }
                break;
            case State::Reach: if (there) { enter(State::Grip); } break;
            case State::Grip: if (timer_ > 0.35) { holding_ = true; enter(State::Lift); } break;
            case State::Lift: if (there || timer_ > 1.0) { enter(State::Carry); } break;
            case State::Carry: if (there) { enter(State::Release); } break;
            case State::Release:
                if (timer_ > 0.15 && holding_) { holding_ = false; ++next_; }
                if (next_ < count_) { if (timer_ > 0.45) { enter(State::Reach); } }
                else if (timer_ > (loop_ ? 2.0 : 0.45)) { enter(State::Look); }
                break;
            case State::Follow: break;
        }
    }

    Geometry geometry_{};
    Axis base_{kLook.yaw, kMaxSpeed, kMaxAcceleration};
    Axis shoulder_{kLookJoints.shoulder, kMaxSpeed, kMaxAcceleration};
    Axis elbow_{kLookJoints.elbow, kMaxSpeed, kMaxAcceleration};
    Axis wrist_{kLookJoints.wrist, kMaxSpeed, kMaxAcceleration};
    double grip_{0.0};
    double timer_{0.0};
    State state_{State::Look};
    bool holding_{false};
    bool loop_;
    Olive olives_[kMaxOlives]{};
    int count_{0};
    int next_{0};  // olives already in the crate, and index of the next one
};

}  // namespace arm
