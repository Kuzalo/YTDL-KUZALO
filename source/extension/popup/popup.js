"use strict";

if (typeof browser === "undefined") {
  // eslint-disable-next-line no-var, no-global-assign
  var browser = chrome;
}

const $status   = document.getElementById("status");
const $url      = document.getElementById("url");
const $message  = document.getElementById("message");
const $buttons  = document.querySelectorAll(".btn");

let currentUrl = "";

// ---------- helpers ----------

function setStatus(state, text) {
  $status.className = `status status-${state}`;
  $status.textContent = text;
}

function showMessage(text, kind) {
  $message.textContent = text;
  $message.className = `message ${kind}`;
}

function hideMessage() {
  $message.className = "message hidden";
  $message.textContent = "";
}

function setButtonsEnabled(enabled) {
  $buttons.forEach((b) => { b.disabled = !enabled; });
}

function isYouTubeUrl(url) {
  return /^https?:\/\/(www\.)?(youtube\.com\/watch|youtu\.be\/|youtube\.com\/shorts\/)/.test(url);
}

function cleanYouTubeUrl(url) {
  return url.split("&list=")[0].split("&index=")[0];
}

// ---------- bootstrap ----------

async function init() {
  // Active tab URL
  try {
    const tabs = await browser.tabs.query({ active: true, currentWindow: true });
    const url = tabs[0] && tabs[0].url;
    if (!url || !isYouTubeUrl(url)) {
      $url.textContent = "(open a YouTube video)";
      setButtonsEnabled(false);
    } else {
      currentUrl = cleanYouTubeUrl(url);
      $url.textContent = currentUrl;
    }
  } catch (e) {
    $url.textContent = "(cannot read active tab)";
    setButtonsEnabled(false);
  }

  // Server health
  const health = await browser.runtime.sendMessage({ type: "health" });
  if (!health || !health.ok) {
    setStatus("down", "Server unreachable");
    setButtonsEnabled(false);
    showMessage("Start the server with: ytdlk serve   (or install autostart)", "error");
    return;
  }
  if (health.body && health.body.busy) {
    setStatus("busy", "Server busy");
    setButtonsEnabled(false);
    showMessage("Another download is already running.", "info");
    return;
  }
  setStatus("ok", `Ready · v${health.body.version}`);
}

// ---------- click handler ----------

async function trigger(mode) {
  if (!currentUrl) return;
  hideMessage();
  setButtonsEnabled(false);

  const response = await browser.runtime.sendMessage({
    type: "trigger-download",
    payload: { url: currentUrl, mode, cookies_from_browser: "firefox" },
  });

  if (response && response.ok) {
    showMessage("Progress window opened. You can close this popup.", "success");
    // Auto-close popup after a moment so the user sees the new window.
    setTimeout(() => window.close(), 800);
  } else {
    setButtonsEnabled(true);
    showMessage((response && response.error) || "Failed to start download", "error");
  }
}

$buttons.forEach((btn) => {
  btn.addEventListener("click", () => trigger(btn.dataset.mode));
});

init();
