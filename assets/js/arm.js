// Draws the robot arm. Every joint angle comes from the C++ controller in src/arm,
// the olive positions come from the Python vision program in src/vision.
const INK = '#15181a';
const CRATE = [0.95, 0.24];
const LENGTH = { upper: 1, fore: 0.86, tool: 0.34 };
const TICK = 1 / 100;
const STATES = ['reach', 'grip', 'lift', 'carry', 'release', 'follow', 'look'];

let engine;
async function loadEngine() {
  const bytes = await (await fetch('assets/arm/arm.wasm')).arrayBuffer();
  const { exports } = (await WebAssembly.instantiate(bytes)).instance;
  const out = new Float64Array(exports.memory.buffer, exports.output(), 14);
  return {
    load(which, olives) {
      exports.clear(which);
      olives.forEach(({ camera }) => exports.olive(which, ...camera));
    },
    step(which, ticks, manual, x, y) {
      exports.step(which, ticks, manual ? 1 : 0, x, y);
      return { q: [out[0], out[1], out[2]], grip: out[3], state: STATES[out[4]], holding: out[5] === 1, picked: out[6], pulses: [...out.subarray(9, 14)] };
    },
  };
}

export async function startArm({ canvas, which, olives, place, colours, still, onFrame }) {
  engine ??= loadEngine();
  const { load, step } = await engine;
  load(which, olives);
  const hanging = olives.map((o) => [o.true.r, o.true.y]);
  const middle = [0, 1].map((i) => hanging.reduce((sum, o) => sum + o[i], 0) / hanging.length);
  const area = canvas.parentElement;
  const g = canvas.getContext('2d');
  let box = { x: 0, floor: 0, unit: 100, w: 0, h: 0 };
  let cursor = null; let lastMove = -1e9; let gaze = [1.2, 1];
  let paused = still; let visible = true; let frame = 0; let last = 0; let spare = 0;
  let pose = step(which, still ? 190 : 1, false, 0, 0);

  const px = ([x, y]) => [box.x + x * box.unit, box.floor - y * box.unit];
  function resize() {
    const scale = Math.min(devicePixelRatio, 2);
    const w = canvas.offsetWidth; const h = canvas.offsetHeight;
    canvas.width = w * scale; canvas.height = h * scale;
    g.setTransform(scale, 0, 0, scale, 0, 0);
    box = { w, h, ...place(w, h) };
    paint();
  }
  function line(points, width, colour) {
    g.beginPath(); points.forEach((p) => g.lineTo(...p));
    g.lineWidth = width; g.strokeStyle = colour; g.lineCap = 'round'; g.lineJoin = 'round'; g.stroke();
  }
  function disc([x, y], r, fill, ring, width) {
    g.beginPath(); g.arc(x, y, r, 0, 7); g.fillStyle = fill; g.fill();
    if (ring) { g.lineWidth = width; g.strokeStyle = ring; g.stroke(); }
  }
  function olive([x, y], angle) {
    const r = box.unit * 0.062;
    g.save(); g.translate(x, y); g.rotate(angle);
    g.beginPath(); g.ellipse(0, 0, r * 0.78, r * 1.1, 0, 0, 7); g.fillStyle = colours.olive; g.fill();
    g.beginPath(); g.ellipse(-r * 0.25, -r * 0.35, r * 0.14, r * 0.3, 0.3, 0, 7); g.fillStyle = '#ffffff99'; g.fill();
    g.restore();
  }
  function branch() {
    const u = box.unit; const end = [box.x + u * 2.7, box.floor - u * 1.75];
    const start = px([0.86, 1.5]);
    g.beginPath(); g.moveTo(...end); g.quadraticCurveTo(box.x + u * 1.7, box.floor - u * 1.5, ...start);
    g.lineWidth = u * 0.035; g.lineCap = 'round'; g.strokeStyle = colours.wood; g.stroke();
    for (let i = 0; i < 11; i++) {
      const t = i / 10; const k = 1 - t;
      const x = k * k * start[0] + 2 * k * t * (box.x + u * 1.7) + t * t * end[0];
      const y = k * k * start[1] + 2 * k * t * (box.floor - u * 1.5) + t * t * end[1];
      g.save(); g.translate(x, y); g.rotate((i % 2 ? 0.75 : -0.65) - 0.1);
      g.beginPath(); g.ellipse(-u * 0.12, 0, u * 0.14, u * 0.032, 0, 0, 7); g.fillStyle = colours.leaf; g.fill(); g.restore();
    }
    hanging.forEach((o, i) => {
      if (i < pose.picked || (i === pose.picked && pose.holding)) return;
      const [x, y] = px(o); line([[x, y], [x + u * 0.03, y - u * 0.17]], u * 0.012, colours.wood); olive([x, y], 0.15);
    });
  }
  function crate() {
    const u = box.unit; const [x, y] = px(CRATE); const w = u * 0.44; const bottom = box.floor;
    for (let i = 0; i < pose.picked; i++) olive([x + (i - 2) * u * 0.075, y + u * (i % 2 ? 0.03 : 0.07)], i);
    g.fillStyle = colours.crate;
    g.fillRect(x - w / 2, y + u * 0.06, w, u * 0.055); g.fillRect(x - w / 2, y + u * 0.14, w, u * 0.055);
    g.fillRect(x - w / 2, y + u * 0.02, u * 0.04, bottom - y - u * 0.02); g.fillRect(x + w / 2 - u * 0.04, y + u * 0.02, u * 0.04, bottom - y - u * 0.02);
  }
  function arm() {
    const u = box.unit; const [a, b, c] = pose.q;
    const p0 = [0, 0]; const p1 = [Math.cos(a) * LENGTH.upper, Math.sin(a) * LENGTH.upper];
    const p2 = [p1[0] + Math.cos(a + b) * LENGTH.fore, p1[1] + Math.sin(a + b) * LENGTH.fore];
    const t = a + b + c; const tip = [p2[0] + Math.cos(t) * LENGTH.tool, p2[1] + Math.sin(t) * LENGTH.tool];
    const [s0, s1, s2, s3] = [p0, p1, p2, tip].map(px);
    g.fillStyle = colours.arm; g.beginPath(); g.moveTo(s0[0] - u * 0.26, box.floor); g.lineTo(s0[0] - u * 0.13, s0[1] - u * 0.08); g.lineTo(s0[0] + u * 0.13, s0[1] - u * 0.08); g.lineTo(s0[0] + u * 0.26, box.floor); g.fill();
    line([s0, s1], u * 0.17, colours.arm); line([s1, s2], u * 0.135, colours.arm);
    line([s0, s1], u * 0.03, colours.stripe); line([s1, s2], u * 0.026, colours.stripe);
    // Gripper
    g.save(); g.translate(...s2); g.rotate(-t);
    g.fillStyle = colours.arm; g.fillRect(-u * 0.02, -u * 0.07, u * 0.17, u * 0.14);
    const open = u * (0.115 - 0.05 * pose.grip);
    [-1, 1].forEach((k) => line([[u * 0.14, k * u * 0.05], [u * 0.2, k * open], [u * 0.37, k * open * 0.86]], u * 0.036, colours.arm));
    g.restore();
    disc(s0, u * 0.125, colours.stripe, colours.arm, u * 0.05); disc(s1, u * 0.1, colours.stripe, colours.arm, u * 0.045); disc(s2, u * 0.075, colours.stripe, colours.arm, u * 0.036);
    if (pose.holding) olive(s3, 0.6 - t);
    // Taking the pictures: both cameras see all olives
    if (pose.state === 'look') {
      g.save(); g.setLineDash([u * 0.03, u * 0.03]);
      hanging.forEach((o) => line([[s2[0] + u * 0.1, s2[1] - u * 0.16], px(o)], u * 0.012, colours.sight));
      g.restore();
    }
    // Two cameras look at the target
    const nose = [Math.cos(t), -Math.sin(t)]; const above = [nose[1], -nose[0]]; // the cameras are screwed to the tool, always on the same side
    const target = px(gaze);
    [0.03, 0.16].forEach((along) => {
      const e = [s2[0] + nose[0] * u * along + above[0] * u * 0.16, s2[1] + nose[1] * u * along + above[1] * u * 0.16];
      disc(e, u * 0.066, '#fff', colours.arm, u * 0.026);
      const d = Math.atan2(target[1] - e[1], target[0] - e[0]);
      disc([e[0] + Math.cos(d) * u * 0.024, e[1] + Math.sin(d) * u * 0.024], u * 0.03, INK);
    });
  }
  function paint() {
    g.clearRect(0, 0, box.w, box.h);
    if (colours.floor) { g.fillStyle = colours.floor; g.fillRect(0, box.floor, box.w, box.h); }
    branch(); crate(); arm();
  }
  function tick(now) {
    frame = 0;
    spare += Math.min(0.05, (now - last) / 1000); last = now;
    const ticks = Math.floor(spare / TICK); spare -= ticks * TICK;
    const manual = cursor !== null && now - lastMove < 2600;
    if (manual) {
      const r = canvas.getBoundingClientRect();
      gaze = [(cursor[0] - r.left - box.x) / box.unit, Math.max(0.12, (box.floor - cursor[1] + r.top) / box.unit)];
    } else gaze = pose.holding ? CRATE : (pose.state !== 'look' && hanging[pose.picked]) || middle;
    // The cameras may look anywhere, the arm itself stays clear of the text
    if (ticks) pose = step(which, ticks, manual, Math.max(box.minX ?? -9, gaze[0]), gaze[1]);
    paint(); onFrame?.(pose); run();
  }
  function run() { if (!paused && visible && !frame) frame = requestAnimationFrame(tick); }
  const wake = () => { last = performance.now(); run(); };
  new ResizeObserver(resize).observe(canvas);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; wake(); }).observe(canvas);
  area.addEventListener('pointermove', (e) => { cursor = [e.clientX, e.clientY]; lastMove = performance.now(); }, { passive: true });
  area.addEventListener('pointerleave', () => { cursor = null; });
  resize(); onFrame?.(pose); wake();
  return { pause(value) { paused = value; wake(); } };
}
