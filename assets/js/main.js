import { startArm } from './arm.js';

const $ = (selector, from = document) => from.querySelector(selector);
const $$ = (selector, from = document) => [...from.querySelectorAll(selector)];
const root = document.documentElement;
root.classList.add('js');
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const save = (key, value) => { try { localStorage.setItem(key, value); } catch { /* storage blocked */ } };
const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };

/* The sentence that writes itself while you scroll. */
const story = $('.story');
const storyWrap = $('.storywrap');
let words = [];
function writeStory() {
  if (!words.length) return;
  const box = storyWrap.getBoundingClientRect();
  const progress = (innerHeight * 0.45 - box.top) / (box.height - innerHeight * 0.75);
  words.forEach((word, i) => { word.style.opacity = i < progress * words.length ? 1 : 0.5; });
}
function splitStory() {
  if (calm) return;
  const text = story.textContent;
  story.textContent = '';
  words = text.split(' ').map((w) => {
    const span = document.createElement('span');
    span.textContent = w;
    story.append(span, ' ');
    return span;
  });
  writeStory();
}

/* Everything that moves by itself can be stopped. */
let stopped = calm || read('motion') === 'off';
const colour = (name) => getComputedStyle(root).getPropertyValue(`--${name}`).trim();
const arms = [];
const servos = $$('.servos li');
let shown = 0;

/* What the Python program found, drawn over the two camera pictures */
function drawFindings({ olives, rejected }) {
  const svg = (name, attributes) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', name);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
    return node;
  };
  const found = olives.map((olive) => ['left', 'right'].map((side) => {
    const { u, v, w, h, angle } = olive[side];
    const group = svg('g', {});
    group.append(svg('ellipse', { cx: u, cy: v, rx: w / 2 + 7, ry: h / 2 + 7, transform: `rotate(${angle} ${u} ${v})` }));
    if (side === 'left') {
      const label = svg('text', { x: u, y: v + Math.max(w, h) / 2 + 42 });
      label.textContent = `${Math.round(olive.distance)} mm`;
      group.append(label);
    }
    $(`#eye-${side}`).append(group);
    return group;
  }));
  rejected.forEach(({ u, v, w, h, reason }) => {
    const group = svg('g', { class: 'no' });
    const [x, y] = [w / 2 + 5, h / 2 + 5];
    group.append(svg('rect', { x: u - x, y: v - y, width: 2 * x, height: 2 * y, rx: 6 }));
    group.append(svg('text', { x: u, y: v - y - 12, 'data-reason': reason }));
    $('#eye-left').append(group);
  });
  labelRejected();
  return found;
}
function labelRejected() {
  const words = root.lang === 'de' ? { shape: 'Form passt nicht', colour: 'Farbe passt nicht' } : { shape: 'wrong shape', colour: 'wrong colour' };
  $$('#eye-left [data-reason]').forEach((label) => { label.textContent = words[label.dataset.reason]; });
}

fetch('assets/arm/olives.json').then((r) => r.json()).then((seen) => {
  const found = drawFindings(seen);
  return Promise.all([startArm({
    canvas: $('#arm'), which: 0, olives: seen.olives, still: stopped,
    colours: { arm: colour('arm'), stripe: colour('arm-line'), wood: colour('wood'), leaf: colour('leaf'), olive: colour('olive'), crate: colour('crate'), floor: colour('ground'), sight: colour('on-main') },
    place(w, h) {
      if (w > 1200) return { x: w * 0.4, floor: h * 0.94, unit: Math.min(h * 0.262, w * 0.165), minX: 0.4 };
      if (w > 900) return { x: w * 0.24, floor: h * 0.94, unit: Math.min(h * 0.24, w * 0.16), minX: 0.4 };
      return { x: w * 0.2, floor: $('#portrait').offsetTop + 6, unit: Math.min(w * 0.33, 150) };
    },
  }),
  startArm({
    canvas: $('#arm2'), which: 1, olives: seen.olives, still: stopped,
    colours: { arm: colour('accent'), stripe: colour('ink'), wood: '#8d6a48', leaf: '#87a84a', olive: '#a3c241', crate: '#e8eae6', floor: '#23282b', sight: '#fff' },
    place: (w, h) => ({ x: w * 0.2, floor: h * 0.92, unit: Math.min(w * 0.42, h * 0.5) }),
    onFrame({ pulses, picked, state }) {
      const now = performance.now();
      if (now - shown < 90) return;
      shown = now;
      pulses.forEach((us, i) => {
        servos[i].style.setProperty('--us', us);
        servos[i].lastElementChild.textContent = `${Math.round(us)} µs`;
      });
      const busy = state !== 'look' && state !== 'follow';
      found.forEach((pair, i) => pair.forEach((group) => {
        group.classList.toggle('now', busy && i === picked);
        group.classList.toggle('done', i < picked);
      }));
    },
  }),
]); }).then((list) => { arms.push(...list); arms.forEach((arm) => arm.pause(stopped)); }).catch(() => { /* the page works without the arm */ });
const films = $$('video');
function labelMotion() {
  const de = root.lang === 'de';
  const button = $('#motion');
  if (stopped) button.textContent = de ? 'Animation an' : 'Motion on';
  else button.textContent = de ? 'Animation aus' : 'Motion off';
  root.classList.toggle('stopped', stopped);
  labelRejected();
}
$('#motion').addEventListener('click', () => {
  stopped = !stopped;
  save('motion', stopped ? 'off' : 'on');
  arms.forEach((arm) => arm.pause(stopped));
  films.forEach((film) => { if (stopped) film.pause(); });
  labelMotion();
});

/* Language: English is in the page, German is loaded when needed. */
const texts = $$('[data-i18n]');
const english = Object.fromEntries(texts.map((el) => [el.dataset.i18n, el.innerHTML]));
const labels = $$('[data-alt-de]').map((el) => {
  const attribute = el.tagName === 'IMG' ? 'alt' : 'aria-label';
  return { el, attribute, en: el.getAttribute(attribute) };
});
let german;
async function setLanguage(lang) {
  if (lang === 'de' && !german) {
    try { german = await (await fetch('assets/i18n/de.json')).json(); } catch { return; }
  }
  const de = lang === 'de';
  texts.forEach((el) => { el.innerHTML = (de && german[el.dataset.i18n]) || english[el.dataset.i18n]; });
  labels.forEach(({ el, attribute, en }) => el.setAttribute(attribute, de ? el.dataset.altDe : en));
  root.lang = lang;
  document.title = de ? 'Jacob Joseph, C++-Softwareentwickler' : 'Jacob Joseph, C++ Software Engineer';
  $('#lang').textContent = de ? 'English' : 'Deutsch';
  $('#lang').lang = de ? 'en' : 'de';
  splitStory();
  labelMotion();
}
$('#lang').addEventListener('click', () => {
  const next = root.lang === 'de' ? 'en' : 'de';
  save('lang', next);
  setLanguage(next);
});
const wanted = new URLSearchParams(location.search).get('lang') || read('lang')
  || (navigator.language.startsWith('de') ? 'de' : 'en');
if (wanted === 'de') setLanguage('de');
else { splitStory(); labelMotion(); }

/* Menu highlight. */
const links = $$('.bar nav a');
const sections = links.map((a) => $(a.getAttribute('href')));
function markMenu() {
  let current = -1;
  sections.forEach((s, i) => { if (s.getBoundingClientRect().top < innerHeight * 0.4) current = i; });
  if (innerHeight + scrollY >= root.scrollHeight - 4) current = sections.length - 1;
  links.forEach((a, i) => a.classList.toggle('on', i === current));
}
let queued = false;
addEventListener('scroll', () => {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => { queued = false; writeStory(); markMenu(); });
}, { passive: true });
addEventListener('resize', writeStory);
markMenu();

/* Films play while they are in view. */
const cinema = new IntersectionObserver((entries) => entries.forEach(({ target, isIntersecting }) => {
  if (isIntersecting && !stopped) target.play().catch(() => { /* the controls stay usable */ });
  else target.pause();
}), { threshold: 0.35 });
films.forEach((film) => cinema.observe(film));

/* The four machines: the one in the middle of the screen drives the picture. */
const stage = $('.stage');
const steps = $$('.steps li');
if (!calm) {
  // Calculated from the scroll position, so it is also right after a reload or a jump.
  const showStep = () => {
    const line = innerHeight * 0.55;
    const n = Math.max(0, steps.findLastIndex((step) => step.getBoundingClientRect().top <= line));
    if (stage.dataset.step === String(n) && steps[n].classList.contains('now')) return;
    stage.dataset.step = n;
    steps.forEach((step, i) => step.classList.toggle('now', i === n));
  };
  addEventListener('scroll', showStep, { passive: true });
  addEventListener('resize', showStep);
  showStep();
}

/* Project panels slide over each other. A tall panel first scrolls to its end. */
const panels = $$('.panel');
const fit = () => panels.forEach((p) => p.style.setProperty('--stop', `${Math.min(0, innerHeight - p.offsetHeight)}px`));
const sizes = new ResizeObserver(fit);
panels.forEach((p) => sizes.observe(p));
addEventListener('resize', fit);

/* The exit sign is crossed out when it comes into view. */
new IntersectionObserver((entries, self) => entries.forEach((e) => {
  if (e.isIntersecting) { e.target.classList.add('gone'); self.disconnect(); }
}), { threshold: 0.7 }).observe($('.exit'));

/* Screenshots open large. */
const zoom = $('#zoom');
$$('.shot').forEach((button) => button.addEventListener('click', () => {
  const small = $('img', button);
  const large = $('img', zoom);
  large.src = small.src;
  large.alt = small.alt;
  zoom.showModal();
}));
zoom.addEventListener('click', (e) => { if (e.target === zoom) zoom.close(); });
