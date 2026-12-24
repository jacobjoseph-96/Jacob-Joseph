"""Draws a stereo picture of olives on a branch, so the true positions are known exactly.

Every pixel sends a ray through a pinhole camera to simple shapes (ellipsoids, leaves, tubes).
Units are mm in the frame of the left camera: x right, y down, z forward.
"""

from dataclasses import dataclass

import cv2
import numpy as np

from .olives import Camera

WIDTH, HEIGHT = 1280, 720
OLIVE_HALF_AXES = (12, 17, 12)
# Ground truth in the robot's base frame: reach in mm, height in mm, yaw in degrees.
OLIVES = [(245, 305, -12), (275, 362, 2), (305, 265, -4), (355, 317, 8), (405, 257, 12)]

SUN = np.array([-0.50, -0.72, -0.48]) / np.linalg.norm([-0.50, -0.72, -0.48])    # towards the sun
SUN_COLOUR = np.array([3.0, 2.8, 2.35])
SKY_COLOUR = np.array([0.62, 0.72, 0.74])
GROUND_COLOUR = np.array([0.16, 0.20, 0.10])


# Small helpers

def to_camera(reach, height, yaw_degrees):
    yaw = np.radians(yaw_degrees)
    return np.array([reach * np.sin(yaw) + 25, 315 - height, reach * np.cos(yaw) - 45])


def to_base(point):
    """Camera point to (reach mm, height mm, yaw rad)."""
    forward, side = point[2] + 45, point[0] - 25
    return np.hypot(forward, side), 315 - point[1], np.arctan2(side, forward)


def dot(a, b):
    return np.einsum('...i,...i->...', a, b)


def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def rgb(r, g, b):
    """Screen colour to linear light, because light adds up linearly."""
    return (np.array([r, g, b]) / 255) ** 2.2


def smoothstep(low, high, x):
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


CUBE = np.array(list(np.ndindex(2, 2, 2))) * 2 - 1
GRID = np.random.default_rng(1).random((32, 32, 32), dtype=np.float32)


def noise(p):
    """Smooth random pattern in space, 0..1."""
    cell = np.floor(p).astype(int)
    f = p - cell
    f = f * f * (3 - 2 * f)
    total = 0
    for corner in np.ndindex(2, 2, 2):
        weight = np.prod(np.where(corner, f, 1 - f), axis=-1)
        i, j, k = np.moveaxis((cell + corner) % 32, -1, 0)
        total = total + weight * GRID[i, j, k]
    return total


# Shapes. hit() returns the ray length (inf for a miss), paint() the colour, normal and gloss.

@dataclass(frozen=True)
class Ellipsoid:
    centre: np.ndarray
    axes: np.ndarray      # rows are the directions of the three half axes
    half: np.ndarray
    kind: str             # olive, berry or gall

    def bounds(self):
        return self.centre, self.half.max()

    def corners(self):
        return self.centre + CUBE * self.half.max()

    def hit(self, origin, ray):
        # Stretch space until the ellipsoid is a unit sphere, then solve the quadratic equation.
        o = (origin - self.centre) @ self.axes.T / self.half
        d = ray @ self.axes.T / self.half
        a, b, c = dot(d, d), dot(o, d), dot(o, o) - 1
        root = b * b - a * c
        t = (-b - np.sqrt(np.maximum(root, 0))) / a
        return np.where((root > 0) & (t > 0), t, np.inf)

    def paint(self, point, ray):
        p = (point - self.centre) @ self.axes.T / self.half
        normal = unit(p / self.half @ self.axes)
        soft = noise(p * 1.7 + self.centre)[:, None]
        fine = noise(p * 9 + self.centre)[:, None]
        if self.kind == "olive":
            colour = rgb(142, 160, 36) * (1 - soft) + rgb(176, 184, 58) * soft
            colour = colour * (1 + 0.3 * smoothstep(0.78, 0.88, fine))    # small pale dots
            cap = smoothstep(-0.965, -0.985, p[:, 1])[:, None]
            colour = colour * (1 - cap) + rgb(92, 84, 40) * cap
            return colour, normal, 0.55
        if self.kind == "berry":
            return rgb(178, 18, 24) * (0.75 + 0.5 * soft), normal, 0.8
        colour = rgb(116, 70, 36) * (0.55 + 0.9 * noise(p * 5 + self.centre)[:, None])
        return colour, normal, 0.08


@dataclass(frozen=True)
class Leaf:
    base: np.ndarray
    axes: np.ndarray      # rows: along the leaf, across it, and its normal
    length: float
    width: float
    bend: float
    young: bool = False   # young leaves have the same yellow green as the olives
    bitten: bool = False
    kind: str = "leaf"

    CUP = 0.022           # the two halves rise a little from the midrib
    STALK = 8             # mm without blade, so the leaf starts outside the branch

    def bounds(self):
        return self.base + self.axes[0] * self.length / 2, self.length * 0.62

    def corners(self):
        s, t = np.meshgrid(np.linspace(0, self.length, 5), (-self.width / 2, 0, self.width / 2))
        return self.base + np.stack([s, t, self.CUP * t * t - self.bend * s * s], -1).reshape(-1, 3) @ self.axes

    def inside(self, s, t):
        along = np.clip((s - self.STALK) / (self.length - self.STALK), 0, 1)
        power = 0.55 if self.bitten else 0.85
        half = self.width / 2 * (4 * along * (1 - along)) ** power * (1.12 - 0.24 * along)
        half = np.maximum(half, 0.45 * (s < self.length / 2))
        inside = (s > 0) & (s < self.length) & (abs(t) < half)
        if self.bitten:
            for bite_s, bite_t, radius in ((0.62, 0.52, 0.27), (0.30, -0.56, 0.22)):
                bite = np.hypot(s - bite_s * self.length, t - bite_t * self.width)
                inside &= bite > radius * self.width
        return inside

    def hit(self, origin, ray):
        # The blade is the curved surface n = cup * t^2 - bend * s^2, again a quadratic equation.
        o, d = (origin - self.base) @ self.axes.T, ray @ self.axes.T
        curve = np.array([-self.bend, self.CUP, 0])
        a = dot(curve * d, d)
        b = 2 * dot(curve * o, d) - d[..., 2]
        c = dot(curve * o, o) - o[..., 2]
        root = b * b - 4 * a * c
        q = -(b + np.copysign(np.sqrt(np.maximum(root, 0)), b)) / 2
        nearest = np.inf
        with np.errstate(divide="ignore", invalid="ignore"):
            for t in (c / q, q / a):
                p = o + d * np.where(np.isfinite(t), t, 0)[..., None]
                good = (root > 0) & (t > 0) & self.inside(p[..., 0], p[..., 1])
                nearest = np.minimum(nearest, np.where(good, t, np.inf))
        return nearest

    def paint(self, point, ray):
        s, t, _ = ((point - self.base) @ self.axes.T).T
        slope = np.stack([2 * self.bend * s, -2 * self.CUP * t, np.ones_like(s)], -1)
        side = abs(t) / (self.width / 2)
        veins = np.sin((s - abs(t) * 1.5) * 1.9 + 0.6 * np.sin(s))
        slope[:, 0] += 0.07 * veins * smoothstep(0.05, 0.3, side)
        slope[:, 1] += 0.35 * np.sign(t) * smoothstep(0.22, 0.05, side)    # groove at the midrib
        normal = unit(slope @ self.axes)
        back = dot(normal, ray) > 0
        patches = noise(point * 0.13 + self.base)[:, None]
        dark, light = (rgb(84, 104, 26), rgb(120, 134, 36)) if self.young else \
                      (rgb(52, 92, 34), rgb(80, 122, 52))
        colour = dark * (1 - patches) + light * patches
        colour = colour * (1 + 0.10 * veins[:, None])
        colour[back] = rgb(142, 154, 78) if self.young else rgb(122, 150, 104)
        rib = smoothstep(0.62, 0.38, abs(t) / (0.75 - 0.5 * s / self.length))[:, None]
        colour = colour * (1 - rib) + rgb(188, 194, 112) * rib
        normal[back] *= -1
        return colour, normal, 0.32


@dataclass(frozen=True)
class Tube:
    a: np.ndarray
    b: np.ndarray
    radius: float
    kind: str             # bark or stem

    def bounds(self):
        return (self.a + self.b) / 2, np.linalg.norm(self.b - self.a) / 2 + self.radius

    def corners(self):
        return np.concatenate([self.a + CUBE * self.radius, self.b + CUBE * self.radius])

    def hit(self, origin, ray):
        axis = self.b - self.a
        o = origin - self.a
        length2, along_ray, along_o = dot(axis, axis), dot(ray, axis), dot(o, axis)
        a = length2 * dot(ray, ray) - along_ray ** 2
        b = length2 * dot(o, ray) - along_o * along_ray
        c = length2 * (dot(o, o) - self.radius ** 2) - along_o ** 2
        root = b * b - a * c
        t = (-b - np.sqrt(np.maximum(root, 0))) / a
        along = along_o + t * along_ray
        wall = np.where((root > 0) & (along > 0) & (along < length2) & (t > 0), t, np.inf)
        ball = Ellipsoid(self.b, np.eye(3), np.full(3, self.radius), "joint")    # closes the bends
        return np.minimum(wall, ball.hit(origin, ray))

    def paint(self, point, ray):
        axis = self.b - self.a
        along = np.clip(dot(point - self.a, axis) / dot(axis, axis), 0, 1)
        normal = unit(point - self.a - along[:, None] * axis)
        if self.kind == "stem":
            return np.tile(rgb(128, 138, 52), (len(point), 1)), normal, 0.2
        stripes = noise(point * (0.10, 0.75, 0.75))
        knots = noise(point * (0.5, 0.5, 0.5) + 7)
        colour = rgb(124, 108, 88) * (0.25 + 1.1 * stripes * (0.5 + knots))[:, None]
        bumps = np.stack([knots - 0.5, stripes - 0.5, stripes - 0.5], -1)
        return colour, unit(normal + 0.7 * bumps), 0.05


# The plant

def random_frame(rng, along, facing):
    """Axes for a leaf that points along a direction and roughly faces another one."""
    along = unit(np.asarray(along, float))
    facing = unit(np.asarray(facing, float) + rng.normal(0, 0.35, 3))
    normal = unit(facing - dot(facing, along) * along)
    return np.stack([along, np.cross(normal, along), normal])


def curve(points, count):
    """Smooth curve through the given points (Catmull-Rom)."""
    p = np.array([points[0], *points, points[-1]], float)
    path = []
    for i in range(1, len(p) - 2):
        for t in np.linspace(0, 1, count, endpoint=False):
            path.append(0.5 * (2 * p[i] + (p[i + 1] - p[i - 1]) * t
                               + (2 * p[i - 1] - 5 * p[i] + 4 * p[i + 1] - p[i + 2]) * t ** 2
                               + (3 * p[i] - p[i - 1] - 3 * p[i + 1] + p[i + 2]) * t ** 3))
    return np.array([*path, p[-2]])


def tubes(path, start_radius, end_radius, kind):
    radii = np.linspace(start_radius, end_radius, len(path) - 1)
    return [Tube(a, b, r, kind) for a, b, r in zip(path, path[1:], radii)]


def look_at(fruit, camera):
    """Sample rays from both cameras to every fruit: origins, rays, depths, all (view, sample)."""
    grid = np.stack(np.meshgrid(*[np.linspace(-1, 1, 14)] * 2), -1).reshape(-1, 2)
    views = []
    for eye in (0, camera.baseline):
        origin = np.array([eye, 0, 0])
        for one in fruit:
            points = one.centre - origin + (grid * one.half[:2]) @ one.axes[:2]
            rays = points / points[:, 2:]
            views.append((np.broadcast_to(origin, rays.shape), rays, one.hit(origin, rays)))
    return [np.array(part) for part in zip(*views)]


def hides(leaf, sight, limit=0.05):
    """True if the leaf covers more than a little of any fruit in one of the two pictures."""
    origins, rays, depths = sight
    seen = np.isfinite(depths)
    hidden = (leaf.hit(origins, rays) < depths) & seen
    return (hidden.sum(1) > limit * seen.sum(1)).any()


def ellipsoid(rng, centre, half, kind, tilt=0.16):
    down = unit(np.array([rng.normal(0, tilt), 1, rng.normal(0, tilt)]))
    side = unit(np.cross(down, [0, 0, 1]))
    return Ellipsoid(np.asarray(centre, float), np.stack([side, down, np.cross(side, down)]),
                     np.array(half, float), kind)


def build(centres, seed=4, camera=Camera()):
    """Everything in front of the camera: branch, fruit, twigs, leaves and the decoys."""
    rng = np.random.default_rng(seed)
    olives = [ellipsoid(rng, c, OLIVE_HALF_AXES, "olive") for c in centres]
    branch = curve([(-340, -76, 376), (-190, -96, 330), (-60, -116, 296), (60, -124, 300),
                    (180, -112, 335), (430, -132, 420)], 8)
    shapes = olives + tubes(branch, 8.5, 5, "bark")

    berry = ellipsoid(rng, (-112, -12, 285), (9.5, 9.5, 9.5), "berry")
    gall = ellipsoid(rng, (176, -20, 338), (11, 12, 11), "gall")
    shapes += [berry, gall]

    twigs = []
    for fruit in [*olives, berry, gall]:
        top = fruit.centre - fruit.axes[1] * fruit.half[1]
        start = branch[np.argmin(abs(branch[:, 0] - top[0] - rng.uniform(4, 22)))]
        middle = start * 0.45 + top * 0.55 + (rng.uniform(2, 9), 0, 4)
        path = curve([start, middle, top], 5)
        shapes += tubes(path[:7], 2.1, 1.3, "bark") + tubes(path[6:], 1.1, 0.8, "stem")
        twigs.append(path)
    for x, y in ((-215, 5), (-158, -30), (228, 20), (130, -62), (-20, -72)):    # twigs without fruit
        start = branch[np.argmin(abs(branch[:, 0] - x))]
        end = np.array([x + rng.uniform(-12, 12), y, start[2] + rng.uniform(-10, 30)])
        path = curve([start, (start + end) / 2 + (rng.uniform(-9, 9), 0, 5), end], 5)
        shapes += tubes(path, 2.0, 0.8, "bark")
        twigs.append(path)

    # A broad leaf with bites: green and nearly as round as an olive, but the wrong outline.
    bitten = Leaf(twigs[-3][-1], random_frame(rng, (-0.15, 1, -0.1), (-0.2, -0.3, -1)),
                  46, 33, 0.002, young=True, bitten=True)
    sight = look_at([*olives, berry, gall], camera)
    leaves = [] if hides(bitten, sight) else [bitten]
    places = [(path, i) for path in twigs for i in (2, 4, 5, 6)]
    places += [(path, i) for path in twigs[len(olives) + 2:] for i in (6, 7, 8, 9, 9)]
    places += [(branch, i) for i in range(1, len(branch) - 1) for _ in range(2)]
    for path, i in places:
        tangent = unit(path[i + 1] - path[i])
        sideways = rng.choice([-1, 1]) * np.array([1, 0, 0]) + (0, rng.uniform(-0.9, 0.9), 0)
        along = tangent * 0.5 + sideways + (0, 0.25, rng.uniform(-0.45, 0.35))
        leaf = Leaf(path[i], random_frame(rng, along, (-0.15, -0.55, -1)), rng.uniform(48, 72),
                    rng.uniform(9, 13), rng.uniform(0.0005, 0.005), young=rng.random() < 0.25)
        if not hides(leaf, sight):
            leaves.append(leaf)
    return shapes + leaves


# The picture

def background(rng, shift):
    """Blurred orchard far away. It moves a little between the views, like real distant trees."""
    height, width = HEIGHT // 4, WIDTH // 4 + 20    # quarter size is enough, it is blurred anyway
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    glow = np.exp(-((x - 0.18) ** 2 / 0.10 + (y + 0.05) ** 2 / 0.35))[..., None]
    picture = rgb(6, 74, 50) * (1 - y[..., None]) + rgb(3, 40, 30) * y[..., None]
    picture = (picture + glow * rgb(118, 176, 140)).astype(np.float32)

    def blob(centre, axes, angle, colour, strength):
        """Mixes one soft patch into the picture."""
        cover = np.zeros((height, width), np.float32)
        cv2.ellipse(cover, centre, axes, angle, 0, 360, strength, -1, cv2.LINE_AA)
        picture[:] += cover[..., None] * (colour.astype(np.float32) - picture)

    def place():
        return int(rng.uniform(0, width)), int(rng.uniform(0, height))

    for _ in range(90):    # crowns of far trees
        colour = [rgb(2, 48, 34), rgb(8, 92, 62), rgb(20, 112, 78)][rng.integers(3)]
        blob(place(), (int(rng.uniform(10, 35)), int(rng.uniform(6, 20))), rng.uniform(0, 180), colour, 0.35)
    for trunk_x in (0.33, 0.69, 0.93):
        blob((int(trunk_x * width), int(0.62 * height)), (5, 60), rng.uniform(-9, 9), rgb(14, 40, 32), 0.6)
    picture = cv2.GaussianBlur(picture, (0, 0), 5.5)
    for _ in range(80):    # leaves a little closer
        colour = [rgb(4, 60, 42), rgb(24, 120, 84), rgb(48, 142, 102)][rng.integers(3)]
        blob(place(), (int(rng.uniform(7, 15)), int(rng.uniform(2, 3))), rng.uniform(0, 180), colour, 0.3)
    picture = cv2.GaussianBlur(picture, (0, 0), 2.5)
    for _ in range(26):    # light between the leaves becomes round spots out of focus
        centre = int(rng.uniform(0, width)), int(height * rng.beta(1.3, 2.2))
        radius = int(rng.uniform(5, 9))
        blob(centre, (radius, radius), 0, rgb(150, 206, 172), rng.uniform(0.08, 0.28))
    picture = cv2.GaussianBlur(picture, (0, 0), 1.0)
    picture = cv2.resize(picture, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    return picture[:, 40 + shift:40 + shift + WIDTH]


def rays_for(shape, eye, camera, scale):
    """The part of the picture where the shape can be, and the rays through its pixels."""
    x, y, z = (shape.corners() - eye).T
    us, vs = camera.cx + camera.focal * x / z, camera.cy + camera.focal * y / z
    left, right = np.clip([(us.min() - 3) * scale, (us.max() + 3) * scale], 0, WIDTH * scale).astype(int)
    top, bottom = np.clip([(vs.min() - 3) * scale, (vs.max() + 3) * scale], 0, HEIGHT * scale).astype(int)
    us = ((np.arange(left, right) + 0.5) / scale - 0.5 - camera.cx) / camera.focal
    vs = ((np.arange(top, bottom) + 0.5) / scale - 0.5 - camera.cy) / camera.focal
    rays = np.ones((bottom - top, right - left, 3), np.float32)
    rays[..., 0], rays[..., 1] = us, vs[:, None]
    return (slice(top, bottom), slice(left, right)), rays


def sunlight(points, shape, shapes, centres, radii):
    """1 in the sun, 0 in shadow."""
    centre, radius = shape.bounds()
    offset, reach = centres - centre, radii + radius
    along = offset @ SUN
    near = (along > -reach) & (dot(offset, offset) - along ** 2 < reach ** 2)
    lit = np.ones(len(points), np.float32)
    for i in np.flatnonzero(near):
        if shapes[i] is not shape:    # its own dark side needs no shadow test
            lit[np.isfinite(shapes[i].hit(points, SUN))] = 0
    return lit


def spread(values, samples, sigma):
    """Fills a picture from a few sample pixels by blurring. Real shadows have soft edges too."""
    picture = np.zeros(samples.shape, np.float32)
    picture[samples] = values
    weight = cv2.GaussianBlur(samples.astype(np.float32), (0, 0), sigma)
    return cv2.GaussianBlur(picture, (0, 0), sigma) / np.maximum(weight, 1e-6)


def shade(shape, points, rays, sun):
    colour, normal, gloss = shape.paint(points, rays)
    view = -unit(rays)
    facing = dot(normal, SUN)[:, None]
    up = 0.5 - 0.5 * normal[:, 1:2]
    light = SUN_COLOUR * sun * np.maximum(facing, 0) + SKY_COLOUR * up + GROUND_COLOUR * (1 - up)
    if shape.kind == "leaf":    # sun from behind shines through a leaf
        light = light + SUN_COLOUR * sun * np.maximum(-facing, 0) * (0.5, 0.6, 0.2)
    half = np.maximum(dot(normal, unit(view + SUN)), 0)[:, None]
    rim = (1 - np.maximum(dot(normal, view), 0))[:, None] ** 4
    shine = sun * (0.55 * half ** 90 + 0.10 * half ** 14) * SUN_COLOUR + 0.35 * rim * up * SKY_COLOUR
    return colour * light * 0.62 + gloss * shine


def render(shapes, eye_x=0, camera=Camera(), scale=3, seed=4, brightness=1.0, noise_level=1.6):
    """One picture (BGR, 8 bit) from a camera that stands eye_x mm to the right of the left one."""
    rng = np.random.default_rng(seed + 1000 + int(eye_x))
    eye = np.array([eye_x, 0, 0], np.float32)
    depth = np.full((HEIGHT * scale, WIDTH * scale), np.inf, np.float32)
    owner = np.full(depth.shape, -1, np.int16)
    for i, shape in enumerate(shapes):
        window, rays = rays_for(shape, eye, camera, scale)
        distance = shape.hit(eye, rays)
        front = distance < depth[window]
        depth[window][front] = distance[front]
        owner[window][front] = i

    far = background(np.random.default_rng(seed), round(eye_x * 0.5))
    picture = cv2.resize(far, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    centres, radii = (np.array(part) for part in zip(*[shape.bounds() for shape in shapes]))
    for i, shape in enumerate(shapes):
        window, rays = rays_for(shape, eye, camera, scale)
        mine = owner[window] == i
        if mine.any():
            points = eye + rays * np.where(mine, depth[window], 1)[..., None]
            samples = np.zeros_like(mine)
            samples[::scale, ::scale] = mine[::scale, ::scale]    # one shadow test per final pixel
            if not samples.any():
                samples = mine
            lit = sunlight(points[samples], shape, shapes, centres, radii)
            sun = spread(lit, samples, 2.5 * scale)[mine][:, None]
            picture[window][mine] = shade(shape, points[mine], rays[mine], sun)

    # Averaging the small pixels gives smooth edges. Then exposure, lens blur and sensor noise.
    picture = cv2.resize(picture, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA) * brightness
    picture = cv2.GaussianBlur(picture, (0, 0), 0.55)
    picture = 255 * (1 - np.exp(-1.25 * np.maximum(picture, 0))) ** (1 / 2.2)
    picture = picture + rng.normal(0, noise_level, (HEIGHT, WIDTH, 1)) + rng.normal(0, noise_level / 2, picture.shape)
    return np.clip(picture, 0, 255).astype(np.uint8)[..., ::-1].copy()


def olive_centres():
    return [to_camera(*olive) for olive in OLIVES]


def stereo_pair(centres=None, camera=Camera(), seed=4, **options):
    """Left and right picture of olives at the given centres (default: the five of the demo)."""
    shapes = build(olive_centres() if centres is None else centres, seed, camera)
    return [render(shapes, x, camera, seed=seed, **options) for x in (0, camera.baseline)]
