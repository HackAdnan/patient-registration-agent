// The 3D globe in the hero: a marker per state with patients, and an arc from each to the clinic.
import createGlobe from "./vendor/cobe.js";

const CLINIC = [39.74, -104.99]; // Denver, where the phone number's area code is
const CENTER = [34, -97]; // the point that faces the viewer at rest
const ORANGE = [0.95, 0.42, 0.2];
const BLUE = [0, 0.61, 0.87];
const INTRO_SECONDS = 2.6;
const ARC_SECONDS = 3.4;

const canvas = document.querySelector("canvas[data-markers]");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const radians = (degrees) => (degrees * Math.PI) / 180;

const restingPhi = Math.PI * 1.5 - radians(CENTER[1]);
const restingTheta = radians(CENTER[0]) * 0.75;

let states = [];
let globe;
let turned = 0; // how far the visitor has dragged the globe
let dragStart = null;

function readMarkers() {
  states = JSON.parse(canvas.dataset.markers);
  return [
    { location: CLINIC, size: 0.05, color: BLUE },
    ...states.map(({ location, patients }) => ({
      location,
      size: 0.035 + Math.min(patients, 6) * 0.007,
      color: ORANGE,
    })),
  ];
}

/** A short pulse travels from each state to the clinic, one after another. */
function arcsAt(seconds) {
  return states.map(({ location }, index) => {
    const phase = reducedMotion ? 0.7 : (seconds / ARC_SECONDS + index / states.length) % 1;
    const head = Math.min(phase * 1.6, 1);
    return { from: location, to: CLINIC, progress: [Math.max(0, phase * 1.6 - 0.6), head] };
  });
}

function start() {
  const size = canvas.offsetWidth;
  const pixelRatio = Math.min(devicePixelRatio, 2);
  globe = createGlobe(canvas, {
    devicePixelRatio: pixelRatio,
    width: size * pixelRatio,
    height: size * pixelRatio,
    phi: restingPhi,
    theta: restingTheta,
    scale: 1.12,
    dark: 0,
    diffuse: 1.2,
    shading: 0.45, // partly lit: still round, but the land keeps its own colour
    mapSamples: 24000,
    mapBrightness: 3,
    mapFade: 0.25,
    baseColor: [0.9, 0.96, 1],
    mapColor: [0.16, 0.47, 0.8],
    glowColor: [0.84, 0.92, 1],
    markerColor: ORANGE,
    arcColor: BLUE,
    arcWidth: 1,
    arcHeight: 0.34,
    markers: readMarkers(),
    arcs: arcsAt(0),
  });
  canvas.classList.add("ready");
}

function animate() {
  const startedAt = performance.now();
  let visible = true;
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; }).observe(canvas);

  const frame = (now) => {
    if (visible) {
      const seconds = (now - startedAt) / 1000;
      const remaining = Math.max(0, 1 - seconds / INTRO_SECONDS) ** 3;
      const sway = Math.sin(Math.max(0, seconds - INTRO_SECONDS) * 0.35) * 0.3;
      globe.update({
        phi: restingPhi - remaining * 3.4 + sway + turned,
        arcs: arcsAt(seconds),
      });
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

canvas.addEventListener("pointerdown", (event) => {
  dragStart = event.clientX - turned * 200;
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (dragStart === null) return;
  turned = (event.clientX - dragStart) / 200;
  if (reducedMotion) globe.update({ phi: restingPhi + turned });
});
for (const type of ["pointerup", "pointercancel"]) {
  canvas.addEventListener(type, () => { dragStart = null; });
}
canvas.addEventListener("markerschange", () => {
  globe.update({ markers: readMarkers(), arcs: arcsAt(0) });
});

// Without WebGL the canvas stays transparent and the rest of the page is unaffected.
if (document.createElement("canvas").getContext("webgl")) {
  start();
  if (!reducedMotion) animate();
}
