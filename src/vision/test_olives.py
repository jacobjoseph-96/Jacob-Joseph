"""Run in src/vision:  python -m pytest"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from math import dist
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pick
from vision import scene
from vision.olives import Blob, Camera, detect, find, locate, match

SCENES = 15


def errors(olives, truth):
    """Distance in mm from each measured centre to the nearest true one."""
    return [min(dist(olive.camera, centre) for centre in truth) for olive in olives]


@pytest.fixture(scope="module")
def pair():
    return scene.stereo_pair(scale=2)


# The demo picture

def test_finds_the_five_olives_and_nothing_else(pair):
    for image in pair:
        assert len(find(image)[0]) == 5
    olives, _ = detect(*pair)
    truth = scene.olive_centres()
    nearest = [min(range(5), key=lambda i: dist(olive.camera, truth[i])) for olive in olives]
    assert sorted(nearest) == [0, 1, 2, 3, 4]
    assert max(errors(olives, truth)) < 1.5
    assert [o.distance for o in olives] == sorted(o.distance for o in olives)


def test_rejects_berry_and_gall_by_colour_and_leaves_by_shape(pair):
    _, rejected = detect(*pair)
    assert sum(r.reason == "colour" for r in rejected) == 2
    assert sum(r.reason == "shape" for r in rejected) >= 1


def test_empty_picture_has_no_olives():
    grey = np.full((720, 1280, 3), 90, np.uint8)
    only_leaves = scene.stereo_pair([], scale=1)
    assert detect(grey, grey)[0] == []
    assert detect(*only_leaves)[0] == []


# Distance and matching, by hand

def test_distance_formula():
    # 100 px disparity: z = 800 * 50 / 100 = 400, x = 80 * 400 / 800 = 40, y = -20 * 400 / 800 = -10
    olive = locate(Blob(720, 340, 48, 68, 0), Blob(620, 340, 48, 68, 0), Camera())
    assert olive.camera == pytest.approx((40, -10, 400))
    assert olive.distance == pytest.approx((40 ** 2 + 10 ** 2 + 400 ** 2) ** 0.5)


def test_no_distance_without_positive_disparity():
    blob = Blob(600, 300, 48, 68, 0)
    assert locate(blob, blob, Camera()) is None


@pytest.mark.parametrize("right", [
    Blob(620, 350, 48, 68, 0),    # another row
    Blob(620, 340, 38, 54, 0),    # another size
    Blob(560, 340, 48, 68, 0),    # disparity 160 would mean an olive of 15 mm
    Blob(670, 340, 48, 68, 0),    # disparity 50 would mean an olive of 48 mm
])
def test_wrong_match_is_not_accepted(right):
    assert match([Blob(720, 340, 48, 68, 0)], [right], Camera()) == []


def test_neighbours_in_the_same_row_are_not_mixed_up():
    lefts = [Blob(u, 340, 48, 68, 0) for u in (720, 780, 840)]
    rights = [Blob(u, 340, 48, 68, 0) for u in (740, 620, 680)]
    assert [o.disparity for o in match(lefts, rights, Camera())] == [100, 100, 100]


# Many random scenes

def random_centres(rng, count=5, camera=Camera()):
    """Olives the arm could reach, fully visible and not in front of each other in both views."""
    centres = []
    while len(centres) < count:
        new = scene.to_camera(rng.uniform(240, 420), rng.uniform(245, 365), rng.uniform(-14, 14))
        apart = all(np.hypot((new[0] - eye) / new[2] - (old[0] - eye) / old[2],
                             new[1] / new[2] - old[1] / old[2]) > 19 / new[2] + 19 / old[2]
                    for old in centres for eye in (0, camera.baseline))
        inside = all(abs(camera.focal * (new[0] - eye) / new[2]) < 560 for eye in (0, camera.baseline))
        if apart and inside:
            centres.append(new)
    return centres


def random_scene(seed, scale=1):
    """Returns the errors of all olives that were reported, and how many true ones were found."""
    cv2.setNumThreads(1)
    rng = np.random.default_rng(seed)
    truth = random_centres(rng)
    pictures = scene.stereo_pair(truth, seed=seed, scale=scale, brightness=rng.uniform(0.6, 1.4),
                                 noise_level=rng.uniform(1, 5))
    olives, _ = detect(*pictures)
    found = {min(range(5), key=lambda i: dist(o.camera, truth[i]))
             for o, e in zip(olives, errors(olives, truth)) if e < 10}
    return errors(olives, truth), len(found)


def test_random_scenes():
    with ProcessPoolExecutor(8) as pool:
        results = list(pool.map(random_scene, range(3000, 3000 + SCENES)))
    all_errors = [error for scene_errors, _ in results for error in scene_errors]
    found = sum(count for _, count in results)
    print(f"\n{found} of {5 * SCENES} olives found, mean error {np.mean(all_errors):.2f} mm, "
          f"worst {max(all_errors):.2f} mm")
    # Measured over 100 other scenes: 92 % found, mean 0.8 mm, worst 5.3 mm, 5 of 459 above 3 mm.
    assert found >= 0.80 * 5 * SCENES         # half hidden olives are left out on purpose
    assert np.mean(np.array(all_errors) < 3) > 0.96
    assert max(all_errors) < 6                # never a wild distance


# The robot protocol, with a tiny stand-in for the C++ program

FAKE_ROBOT = '''
import sys
count = 0
for line in sys.stdin:
    word, *numbers = line.split()
    if word == "olive":
        assert len([float(n) for n in numbers]) == 3
        print(f"skip {count} out of reach" if count == SKIP else f"ok {count}")
        count += 1
    elif word == "pick":
        print("state look")
        for t in range(FRAMES):
            print("servo", 20 * t, 1500, 1400, 1300, 1200, 1100)
        for i in range(count):
            if i != SKIP:
                print("picked", i)
        END
'''


@pytest.fixture
def robot(tmp_path):
    def make(skip=-1, frames=101, end="print('done')"):
        script = tmp_path / "robot.py"
        script.write_text(FAKE_ROBOT.replace("SKIP", str(skip)).replace("FRAMES", str(frames))
                          .replace("END", end))
        return [sys.executable, str(script)]
    return make


@pytest.fixture
def three():
    return [locate(Blob(720, v, 48, 68, 0), Blob(620, v, 48, 68, 0), Camera()) for v in (300, 400, 500)]


def test_robot_picks_and_skips(robot, three):
    frames = []
    status, seconds = pick.run_robot(robot(skip=1), three, frames.append)
    assert status == ["picked", "out of reach", "picked"]
    assert seconds == 2.0
    assert len(frames) == 101 and frames[1] == "servo 20 1500 1400 1300 1200 1100\n"


def test_long_output_does_not_block(robot, three):
    status, seconds = pick.run_robot(robot(frames=50_000), three)
    assert status == ["picked"] * 3 and seconds == 999.98


@pytest.mark.parametrize("end, message", [
    ("print('error bad number'); sys.exit(1)", "bad number"),
    ("sys.exit(3)", "exit code 3"),
    ("pass", "stopped before it was done"),
])
def test_robot_failures_are_reported(robot, three, end, message):
    with pytest.raises(pick.PickError, match=message):
        pick.run_robot(robot(end=end), three)


def test_robot_that_stops_at_once_is_reported(tmp_path, three):
    script = tmp_path / "broken.py"
    script.write_text("print('error no power'); raise SystemExit(1)")
    with pytest.raises(pick.PickError, match="no power"):
        pick.run_robot([sys.executable, str(script)], three)


def test_missing_robot_program():
    with pytest.raises(pick.PickError, match="not found"):
        pick.find_robot("no/such/robot")


def test_pictures_from_files_and_no_olives(tmp_path):
    grey = str(tmp_path / "grey.png")
    cv2.imwrite(grey, np.full((720, 1280, 3), 90, np.uint8))
    camera = tmp_path / "camera.json"
    camera.write_text(json.dumps({"focal": 800, "baseline": 50, "cx": 640, "cy": 360}))
    with pytest.raises(pick.PickError, match="no olives"):
        pick.main(["--left", grey, "--right", grey, "--camera", str(camera)])


def test_recording(tmp_path, pair):
    olives, rejected = detect(*pair)
    pick.record(tmp_path, *pair, Camera(), olives, rejected, 5, 12.3)
    result = json.loads((tmp_path / "olives.json").read_text())
    assert cv2.imread(str(tmp_path / "left.webp")).shape == (720, 1280, 3)
    assert len(result["olives"]) == 5 and result["picked"] == 5
    assert result["olives"][0]["true"] == {"r": 0.98, "y": 1.22, "yaw": -0.2094}
    assert {r["reason"] for r in result["rejected"]} == {"colour", "shape"}
