// Progressive enhancement only: every page is complete without this script.

const REFRESH_EVERY = 4000;
// Polling keeps the database awake, so stop once nobody has touched the page for a while.
const STOP_WHEN_IDLE_FOR = 15 * 60 * 1000;

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const localTime = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" });

/** Show timestamps in the viewer's own timezone. Without JavaScript they stay in UTC. */
function localizeTimes(root) {
  for (const element of root.querySelectorAll("time[datetime]")) {
    element.textContent = localTime.format(new Date(element.dateTime));
  }
}

function countUp(element) {
  const target = Number(element.textContent);
  if (reducedMotion || !target) return;
  const startedAt = performance.now();
  const step = (now) => {
    const progress = Math.min((now - startedAt) / 1100, 1);
    element.textContent = Math.round(target * (1 - (1 - progress) ** 3));
    if (progress < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/** Fetch this page again and swap in the regions that changed, so calls can be watched live. */
async function refresh() {
  const response = await fetch(location.href, { headers: { Accept: "text/html" } });
  if (!response.ok) return;
  const page = new DOMParser().parseFromString(await response.text(), "text/html");

  for (const region of document.querySelectorAll("[data-live]")) {
    const next = page.querySelector(`[data-live="${region.dataset.live}"]`);
    if (!next || next.innerHTML === lastSeen.get(region)) continue;
    lastSeen.set(region, next.innerHTML);

    const textByKey = new Map(keyed(region).map((item) => [item.dataset.key, item.innerText]));
    const openPanels = [...region.querySelectorAll("details")].map((panel) => panel.open);
    region.innerHTML = next.innerHTML;
    localizeTimes(region);
    region.querySelectorAll("details").forEach((panel, index) => {
      panel.open = openPanels[index] ?? panel.open;
    });
    for (const item of keyed(region)) {
      item.classList.toggle("is-new", textByKey.get(item.dataset.key) !== item.innerText);
    }
  }

  const globe = document.querySelector("[data-markers]");
  const nextGlobe = page.querySelector("[data-markers]");
  if (globe && nextGlobe && globe.dataset.markers !== nextGlobe.dataset.markers) {
    globe.dataset.markers = nextGlobe.dataset.markers;
    globe.dispatchEvent(new Event("markerschange"));
  }
}

const keyed = (region) => [...region.querySelectorAll("[data-key]")];

// The server's HTML for each region, before times are localized or numbers animated.
const lastSeen = new Map(
  [...document.querySelectorAll("[data-live]")].map((region) => [region, region.innerHTML]),
);

let lastActivity = Date.now();
for (const type of ["pointermove", "keydown", "scroll", "visibilitychange"]) {
  document.addEventListener(type, () => { lastActivity = Date.now(); }, { passive: true });
}

async function poll() {
  const idle = Date.now() - lastActivity > STOP_WHEN_IDLE_FOR;
  if (!document.hidden && !idle) {
    try {
      await refresh();
    } catch {
      // Offline or redeploying. The next round will catch up.
    }
  }
  setTimeout(poll, REFRESH_EVERY);
}

localizeTimes(document);
document.querySelectorAll("[data-count]").forEach(countUp);
if (lastSeen.size) setTimeout(poll, REFRESH_EVERY);
