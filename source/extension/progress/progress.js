"use strict";

if (typeof browser === "undefined") {
  // eslint-disable-next-line no-var, no-global-assign
  var browser = chrome;
}

const SERVER_BASE = "http://127.0.0.1:7531";

const params = new URLSearchParams(window.location.search);
const JOB_ID = params.get("job");
const MODE   = params.get("mode") || "full";
const URL_PARAM = params.get("url") || "";

// ---------- DOM refs ----------

const $title       = document.getElementById("title");
const $modeBadge   = document.getElementById("mode-badge");
const $phaseBadge  = document.getElementById("phase-badge");
const $fill        = document.getElementById("fill");
const $percent     = document.getElementById("percent");
const $speed       = document.getElementById("speed");
const $eta         = document.getElementById("eta");
const $warning     = document.getElementById("warning");
const $result      = document.getElementById("result");
const $resultPath  = document.getElementById("result-path");
const $error       = document.getElementById("error");
const $errorMsg    = document.getElementById("error-message");
const $jobInfo     = document.getElementById("job-info");
const $openFolder  = document.getElementById("open-folder-btn");
const $closeBtn    = document.getElementById("close-btn");
const $errorClose  = document.getElementById("error-close-btn");

// ---------- state ----------

let evtSource = null;
let finished = false;     // download succeeded OR errored OR cancelled
let lastFile = null;
let lastTitle = "";
let myWindowId = null;    // captured at boot so we can re-focus on notification click

// ---------- bootstrap ----------

$modeBadge.textContent = MODE;
$jobInfo.textContent = `job: ${JOB_ID || "?"}`;

(async () => {
  try {
    const win = await browser.windows.getCurrent();
    myWindowId = win.id;
  } catch (_) {
    /* ignore */
  }
})();

if (!JOB_ID) {
  showError("No job_id in URL. Cannot stream progress.");
} else {
  connectSse();
}

// ---------- SSE ----------

function connectSse() {
  try {
    evtSource = new EventSource(`${SERVER_BASE}/events/${JOB_ID}`);
  } catch (e) {
    showError(`Cannot connect to server: ${e}`);
    return;
  }

  evtSource.addEventListener("message", (e) => {
    let data;
    try { data = JSON.parse(e.data); } catch (_) { return; }
    handleEvent(data);
  });

  evtSource.addEventListener("error", () => {
    if (!finished) {
      showError("Lost connection to server. The download may still be running.");
    }
    closeSse();
  });
}

function closeSse() {
  if (evtSource) {
    try { evtSource.close(); } catch (_) {}
    evtSource = null;
  }
}

// ---------- events ----------

function handleEvent(data) {
  if (!data || !data.type) return;

  if (data.type === "metadata") {
    lastTitle = data.title || "";
    if (lastTitle) $title.textContent = lastTitle;
    document.title = `YTDL · ${lastTitle.slice(0, 40)}`;
    return;
  }

  if (data.type === "progress") {
    const pct = Math.max(0, Math.min(100, data.percent || 0));
    $fill.style.width = `${pct}%`;
    $percent.textContent = `${pct.toFixed(1)}%`;
    $speed.textContent = data.speed_mbps ? `${data.speed_mbps.toFixed(2)} MB/s` : "—";
    $eta.textContent = data.eta_sec
      ? `ETA ${formatEta(data.eta_sec)}`
      : "ETA —";
    if (data.phase) {
      const label = data.phase[0].toUpperCase() + data.phase.slice(1);
      $phaseBadge.textContent = label;
      $phaseBadge.classList.remove("badge-muted");
    }
    return;
  }

  if (data.type === "post-process") {
    $phaseBadge.textContent = `Post-process: ${data.step || ""}`;
    $fill.style.width = "100%";
    $percent.textContent = "100%";
    $speed.textContent = "—";
    $eta.textContent = "Finalizing";
    return;
  }

  if (data.type === "done") {
    finished = true;
    closeSse();
    lastFile = data.file || null;
    showSuccess(lastFile, data.title || lastTitle);
    notifyDone(data.title || lastTitle, lastFile);
    return;
  }

  if (data.type === "error") {
    finished = true;
    closeSse();
    showError(data.message || "Download failed");
    return;
  }

  if (data.type === "cancelled") {
    finished = true;
    closeSse();
    // No UI update needed — the window is already closing in this case.
    return;
  }
}

function formatEta(seconds) {
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}m ${s}s`;
}

// ---------- UI states ----------

function showSuccess(file, title) {
  document.body.classList.add("finished");
  $phaseBadge.textContent = "Done";
  $resultPath.textContent = file || "(file path unknown)";
  $result.classList.remove("hidden");
}

function showError(message) {
  document.body.classList.add("finished");
  $phaseBadge.textContent = "Error";
  $errorMsg.textContent = message;
  $error.classList.remove("hidden");
}

// ---------- buttons ----------

$openFolder.addEventListener("click", async () => {
  if (!lastFile) return;
  try {
    await fetch(`${SERVER_BASE}/open-folder`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: lastFile }),
    });
  } catch (e) {
    // Best effort. Failure is non-fatal.
  }
});

$closeBtn.addEventListener("click", () => window.close());
$errorClose.addEventListener("click", () => window.close());

// ---------- close = cancel ----------
// Cancellation is now driven from background.js via browser.windows.onRemoved,
// which is more reliable than beforeunload+sendBeacon in popup windows. Here
// we only need to release the SSE connection on unload to avoid log noise.

window.addEventListener("pagehide", () => {
  closeSse();
});

// ---------- Windows notification on done ----------

function notifyDone(title, file) {
  try {
    const notificationId = `ytdlk-done-${Date.now()}`;
    browser.notifications.create(notificationId, {
      type: "basic",
      iconUrl: browser.runtime.getURL("icons/icon-128.png"),
      title: "Download complete",
      message: title || file || "Your YouTube download is ready.",
    });

    // Click on the notification → bring this progress window to the front.
    const handler = (clickedId) => {
      if (clickedId !== notificationId) return;
      browser.notifications.onClicked.removeListener(handler);
      if (myWindowId !== null) {
        try {
          browser.windows.update(myWindowId, { focused: true, drawAttention: true });
        } catch (_) { /* ignore */ }
      }
      try { browser.notifications.clear(clickedId); } catch (_) { /* ignore */ }
    };
    browser.notifications.onClicked.addListener(handler);
  } catch (e) {
    // Permission not granted or API unavailable — silently ignore.
  }
}
