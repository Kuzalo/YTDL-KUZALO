"use strict";

// Bridges Firefox extension contexts (content script, popup) to the local
// ytdl-kuzalo Flask server. Required because content scripts on https://youtube.com
// cannot fetch http://127.0.0.1 directly (mixed content policy).
//
// Flow:
//   trigger-download payload = {url, mode, codec, audio_format, cookies_from_browser}
//   -> POST /download -> open progress popup window owning the SSE stream and
//   the cancel-on-close logic (window close -> POST /jobs/<id>/cancel via
//   browser.windows.onRemoved).
//
// Probe flow (lazy, on dropdown open):
//   probe message -> fetch /probe -> cache by URL -> return formats info.

const SERVER_BASE = "http://127.0.0.1:7531";
const REQUEST_TIMEOUT_MS = 8000;
const POPUP_WIDTH = 450;
const POPUP_HEIGHT = 400;

// ---------- probe cache ----------
// Map<cleanedUrl, FormatInfo>. Never expires within a browser session;
// LRU-evicted past PROBE_CACHE_MAX entries.
const PROBE_CACHE_MAX = 50;
const PROBE_TIMEOUT_MS = 15000;
const probeCache = new Map();

function cacheGet(url) {
  if (!probeCache.has(url)) return null;
  // Re-insert to mark as recently-used (Map preserves insertion order).
  const v = probeCache.get(url);
  probeCache.delete(url);
  probeCache.set(url, v);
  return v;
}

function cacheSet(url, info) {
  if (probeCache.has(url)) probeCache.delete(url);
  probeCache.set(url, info);
  while (probeCache.size > PROBE_CACHE_MAX) {
    const oldestKey = probeCache.keys().next().value;
    probeCache.delete(oldestKey);
  }
}

async function probeFormats(url, cookiesFromBrowser) {
  const cached = cacheGet(url);
  if (cached) return { ok: true, formats: cached, cached: true };

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
  try {
    const res = await fetch(`${SERVER_BASE}/probe`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      mode: "cors",
      credentials: "omit",
      signal: controller.signal,
      body: JSON.stringify({ url, cookies_from_browser: cookiesFromBrowser || "firefox" }),
    });
    const body = await res.json().catch(() => null);
    if (!res.ok || !body || !body.ok) {
      return { ok: false, error: (body && body.error) || `HTTP ${res.status}` };
    }
    cacheSet(url, body.formats);
    return { ok: true, formats: body.formats, cached: false };
  } catch (e) {
    return { ok: false, error: String(e) };
  } finally {
    clearTimeout(timer);
  }
}

if (typeof browser === "undefined") {
  // eslint-disable-next-line no-var, no-global-assign
  var browser = chrome;
}

async function timedFetch(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function checkHealth() {
  try {
    const res = await timedFetch(`${SERVER_BASE}/health`);
    if (!res.ok) return { ok: false, status: res.status };
    const body = await res.json();
    return { ok: true, body };
  } catch (e) {
    return { ok: false, error: String(e) };
  }
}

async function startDownload(payload) {
  try {
    const res = await timedFetch(`${SERVER_BASE}/download`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      mode: "cors",
      credentials: "omit",
      body: JSON.stringify(payload),
    });
    let body = null;
    try { body = await res.json(); } catch (_) {}
    return { ok: res.ok, status: res.status, body };
  } catch (e) {
    return { ok: false, error: String(e) };
  }
}

// windowId -> jobId for popups currently open. Lives in the (now persistent)
// background page so we can react to window close events even if progress.js
// never gets a chance to run its own teardown.
const activeWindows = new Map();

async function openProgressWindow(jobId, mode, sourceUrl) {
  const params = new URLSearchParams({
    job: jobId,
    mode,
    url: sourceUrl || "",
  });
  const url = browser.runtime.getURL("progress/progress.html") + "?" + params.toString();
  const win = await browser.windows.create({
    url,
    type: "popup",
    width: POPUP_WIDTH,
    height: POPUP_HEIGHT,
  });
  if (win && typeof win.id === "number") {
    activeWindows.set(win.id, jobId);
  }
}

// Closing the progress window cancels the running job. The previous
// progress.js beforeunload + sendBeacon path was unreliable: sendBeacon with a
// JSON Blob triggers a CORS preflight that the browser tears down mid-unload.
// windows.onRemoved fires from the privileged background context — no CORS
// preflight, no unload race. The server's /cancel endpoint is idempotent: a
// no-op if the job already finished, so we don't need to track that state.
browser.windows.onRemoved.addListener(async (windowId) => {
  const jobId = activeWindows.get(windowId);
  if (!jobId) return;
  activeWindows.delete(windowId);
  try {
    await fetch(`${SERVER_BASE}/jobs/${jobId}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
  } catch (_) {
    // Server unreachable (already shut down, etc.). Non-fatal — the popup is
    // closing regardless.
  }
});

// Handle one-shot messages from content scripts and popup.
// Returns: { ok: true } if a download window was opened, { ok: false, ... } otherwise.
browser.runtime.onMessage.addListener(async (msg) => {
  if (!msg) return { ok: false, error: "empty message" };

  if (msg.type === "health") {
    return await checkHealth();
  }

  if (msg.type === "probe") {
    return await probeFormats(msg.url, msg.cookies_from_browser);
  }

  if (msg.type === "trigger-download") {
    const payload = msg.payload || {};
    if (!payload.url || !payload.mode) {
      return { ok: false, error: "missing url or mode" };
    }
    const r = await startDownload(payload);
    if (!r.ok) {
      let errMsg = "Failed to start download";
      if (r.status === 409) errMsg = "Another download is already running.";
      else if (r.body && r.body.error) errMsg = r.body.error;
      else if (r.error) errMsg = r.error;
      return { ok: false, status: r.status || 0, error: errMsg };
    }
    const jobId = r.body && r.body.job_id;
    if (!jobId) return { ok: false, error: "Server did not return job_id" };
    try {
      await openProgressWindow(jobId, payload.mode, payload.url);
    } catch (e) {
      return { ok: false, error: `Could not open progress window: ${e}` };
    }
    return { ok: true, job_id: jobId };
  }

  return { ok: false, error: "unknown message type" };
});
