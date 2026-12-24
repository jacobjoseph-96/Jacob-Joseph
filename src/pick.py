"""Finds olives in a stereo picture and lets the robot program pick them.

    python pick.py                                      simulated picture
    python pick.py --left l.png --right r.png --camera camera.json
    python pick.py --port COM3                          also sends the servo pulses to a serial port

camera.json holds {"focal": px, "baseline": mm, "cx": px, "cy": px} of rectified pictures.
"""

import argparse
import json
import subprocess
import sys
from math import dist
from pathlib import Path

import cv2

from vision import scene
from vision.olives import Camera, detect

HERE = Path(__file__).resolve().parent
ROBOT_PLACES = [HERE / "arm/build/Release/arm_robot.exe", HERE / "arm/build/arm_robot"]
ARM_UNIT = 250    # mm


class PickError(Exception):
    """Something the user has to know about, shown without a stack trace."""


def find_robot(path=None):
    for place in [Path(path)] if path else ROBOT_PLACES:
        if place.is_file():
            return place
    raise PickError(f"robot program not found: {path or 'build src/arm first, or give --robot'}")


def run_robot(command, olives, on_servo=None):
    """Sends the olives, nearest first. Returns the status of each one and the seconds needed."""
    try:
        robot = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    except OSError as error:
        raise PickError(f"cannot start the robot program: {error}")

    status, by_number = ["no answer"] * len(olives), {}
    answers, seconds, done = 0, 0.0, False
    with robot:
        try:
            # The few input lines fit into the pipe, so write them all, close it, and only then read.
            # Neither program can wait for the other one this way.
            try:
                for olive in olives:
                    robot.stdin.write("olive {:.2f} {:.2f} {:.2f}\n".format(*olive.camera))
                robot.stdin.write("pick\n")
                robot.stdin.close()
            except OSError:
                pass    # the robot stopped early, its output says why

            for line in robot.stdout:
                word, _, rest = line.strip().partition(" ")
                if word == "error":
                    raise PickError(f"robot: {rest}")
                if word in ("ok", "skip") and answers < len(olives):
                    number, _, reason = rest.partition(" ")
                    by_number[number] = answers
                    status[answers] = "accepted" if word == "ok" else reason
                    answers += 1
                elif word == "servo":
                    seconds = int(rest.split()[0]) / 1000
                    if on_servo:
                        on_servo(line)
                elif word == "picked" and rest in by_number:
                    status[by_number[rest]] = "picked"
                elif word == "done":
                    done = True
        except BaseException:
            robot.kill()    # also after Ctrl+C the arm must not go on alone
            raise
    if robot.returncode != 0 or not done:
        raise PickError(f"the robot program stopped before it was done (exit code {robot.returncode})")
    return status, seconds


def open_port(name):
    try:
        import serial
    except ImportError:
        raise PickError("--port needs pyserial: pip install pyserial")
    try:
        return serial.Serial(name, 115200)
    except serial.SerialException as error:
        raise PickError(f"cannot open {name}: {error}")


def read_image(path):
    image = cv2.imread(str(path))
    if image is None:
        raise PickError(f"cannot read the picture {path}")
    return image


def load_pictures(args):
    if not args.left and not args.right:
        return *scene.stereo_pair(), Camera()
    if not (args.left and args.right and args.camera):
        raise PickError("--left, --right and --camera belong together")
    try:
        camera = Camera(**json.loads(Path(args.camera).read_text()))
    except (OSError, ValueError, TypeError) as error:
        raise PickError(f"cannot use {args.camera}: {error}")
    left, right = read_image(args.left), read_image(args.right)
    if left.shape != right.shape:
        raise PickError("the two pictures must have the same size")
    return left, right, camera


def ellipse(blob, *extra):
    return {key: round(getattr(blob, key), 1) for key in ("u", "v", "w", "h", *extra)}


def to_record(olive, truth):
    centre = min(truth, key=lambda centre: dist(centre, olive.camera))
    reach, height, yaw = scene.to_base(centre)
    return {"left": ellipse(olive.left, "angle"), "right": ellipse(olive.right, "angle"),
            "disparity": round(olive.disparity, 2),
            "camera": [round(value, 2) for value in olive.camera],
            "distance": round(olive.distance, 1),
            "true": {"r": round(float(reach) / ARM_UNIT, 4), "y": round(float(height) / ARM_UNIT, 4),
                     "yaw": round(float(yaw), 4)},
            "error": round(dist(centre, olive.camera), 2)}


def record(folder, left, right, camera, olives, rejected, picked, seconds):
    """Writes the files that the website shows."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, image in (("left", left), ("right", right)):
        _, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, 85])
        (folder / f"{name}.webp").write_bytes(data.tobytes())
    truth = scene.olive_centres()
    # Both wrong colours and the lowest wrong shape: they hang free, so the drawing stays readable.
    rejected = sorted(rejected, key=lambda r: (r.reason != "colour", -r.blob.v))[:3]
    result = {"baseline": camera.baseline, "focal": camera.focal,
              "width": left.shape[1], "height": left.shape[0],
              "olives": [to_record(olive, truth) for olive in olives],
              "rejected": [{**ellipse(r.blob), "reason": r.reason} for r in rejected],
              "picked": picked, "seconds": seconds}
    (folder / "olives.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Finds olives in a stereo picture and picks them.")
    parser.add_argument("--left", help="left picture")
    parser.add_argument("--right", help="right picture")
    parser.add_argument("--camera", help="json file with focal, baseline, cx, cy")
    parser.add_argument("--robot", help="path of the arm_robot program")
    parser.add_argument("--port", help="serial port of the servo controller, for example COM3")
    parser.add_argument("--record", metavar="DIR", help="write the pictures and results for the website")
    args = parser.parse_args(argv)
    if args.record and args.left:
        parser.error("--record needs the simulated picture, only there the true positions are known")
    return args


def main(argv=None):
    args = parse_arguments(argv)
    left, right, camera = load_pictures(args)
    olives, rejected = detect(left, right, camera)
    if not olives:
        raise PickError("no olives found")

    command = [str(find_robot(args.robot))]
    if args.port:
        with open_port(args.port) as port:
            status, seconds = run_robot([*command, "--realtime"], olives,
                                        lambda line: port.write(line.encode("ascii")))
    else:
        status, seconds = run_robot(command, olives)

    print("olive  distance  status")
    for number, (olive, text) in enumerate(zip(olives, status), start=1):
        print(f"{number:5}  {olive.distance:5.1f} mm  {text}")
    picked = status.count("picked")
    print(f"{picked} of {len(olives)} olives picked in {seconds:.1f} s, "
          f"{len(rejected)} other things ignored")
    if args.record:
        record(args.record, left, right, camera, olives, rejected, picked, seconds)
        print(f"recording written to {args.record}")


if __name__ == "__main__":
    try:
        main()
    except PickError as error:
        sys.exit(f"pick.py: {error}")
