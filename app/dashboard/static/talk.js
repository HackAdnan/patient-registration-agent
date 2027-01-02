// "Talk to Ava": a voice call from the browser, for anyone who can't dial a U.S. number.

const root = document.querySelector("[data-talk]");
const find = (name) => root.querySelector(`[data-talk-${name}]`);
const idle = find("idle");
const panel = find("panel");
const status = find("status");
const level = find("level");
const liveLink = find("live");
const button = find("button");

let vapi;
let active = false;

function show(text, { inCall }) {
  active = inCall;
  status.textContent = text;
  panel.hidden = false;
  idle.hidden = inCall;
  button.textContent = inCall ? "End call" : "Close";
  if (!inCall) level.style.setProperty("--level", 0);
}

function explain(error) {
  const detail = JSON.stringify(error?.message ?? error?.error ?? error ?? "").toLowerCase();
  if (/notallowed|permission|denied/.test(detail)) {
    return "Your browser blocked the microphone. Allow it for this site, then try again.";
  }
  if (/notfound|device/.test(detail)) return "No microphone was found. Connect one, then try again.";
  return "The call couldn't connect. Please try again, or dial the number instead.";
}

function fail(error) {
  if (!active) return; // the SDK can report one failure more than once
  console.error(error);
  show(explain(error), { inCall: false });
}

async function connect() {
  if (vapi) return;
  // Loaded on demand, because most visitors only look at the dashboard.
  const { default: Vapi } = await import("./vendor/vapi.js");
  vapi = new Vapi(root.dataset.publicKey);
  vapi.on("speech-start", () => active && show("Ava is speaking", { inCall: true }));
  vapi.on("speech-end", () => active && show("Ava is listening", { inCall: true }));
  vapi.on("volume-level", (volume) => level.style.setProperty("--level", volume));
  vapi.on("call-end", () => active && show("The call has ended. Thanks for talking to Ava.", { inCall: false }));
  vapi.on("error", fail);
}

async function startCall() {
  liveLink.hidden = true;
  show("Connecting. Allow the microphone if your browser asks.", { inCall: true });
  try {
    await connect();
    const call = await vapi.start(root.dataset.assistantId);
    if (!call?.id) return; // already reported through the error event
    liveLink.href = `${root.dataset.callsUrl}/${encodeURIComponent(call.id)}`;
    liveLink.hidden = false;
  } catch (error) {
    fail(error);
  }
}

find("start").addEventListener("click", startCall);
button.addEventListener("click", () => {
  if (active) {
    vapi?.stop();
    show("The call has ended. Thanks for talking to Ava.", { inCall: false });
  } else {
    panel.hidden = true;
  }
});
