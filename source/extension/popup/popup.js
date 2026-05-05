"use strict";

if (typeof browser === "undefined") {
  // eslint-disable-next-line no-var, no-global-assign
  var browser = chrome;
}

const $status   = document.getElementById("status");
const $url      = document.getElementById("url");
const $message  = document.getElementById("message");
const $mainBtns = document.querySelectorAll(".btn-main");
const $carets   = document.querySelectorAll(".caret");

const FORMAT_OPTIONS = {
  full: [
    { id: "original", label: "Original",                          payload: { codec: "original" } },
    { id: "h264",     label: "h264 + AAC - .mp4 (max 1080p)",     payload: { codec: "h264" } },
  ],
  video: [
    { id: "original", label: "Original",                          payload: { codec: "original" } },
    { id: "h264",     label: "h264 - .mp4 (max 1080p)",           payload: { codec: "h264" } },
  ],
  audio: [
    { id: "original", label: "Original",                          payload: { audio_format: "original" } },
    { id: "mp3",      label: "MP3",                               payload: { audio_format: "mp3" } },
  ],
};

let currentUrl = "";
let openDropdown = null;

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

function setEnabled(enabled) {
  $mainBtns.forEach((b) => { b.disabled = !enabled; });
  $carets.forEach((b) => { b.disabled = !enabled; });
}

function isYouTubeUrl(url) {
  return /^https?:\/\/(www\.)?(youtube\.com\/watch|youtu\.be\/|youtube\.com\/shorts\/)/.test(url);
}

function cleanYouTubeUrl(url) {
  return url.split("&list=")[0].split("&index=")[0];
}

function closeDropdown() {
  if (openDropdown) {
    openDropdown.remove();
    openDropdown = null;
  }
}

function makeDropdown(mode, group) {
  const dd = document.createElement("div");
  dd.className = "dropdown";
  dd.setAttribute("role", "menu");

  FORMAT_OPTIONS[mode].forEach((opt) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "dropdown-item";
    item.dataset.optId = opt.id;
    if (opt.id === "original") {
      // createElement instead of innerHTML to keep AMO validator clean.
      item.textContent = `${opt.label} `;
      const spinner = document.createElement("span");
      spinner.className = "spinner";
      spinner.textContent = "⚙";
      item.appendChild(spinner);
    } else {
      item.textContent = opt.label;
    }
    item.addEventListener("click", (e) => {
      e.preventDefault();
      closeDropdown();
      trigger(mode, opt.payload);
    });
    dd.appendChild(item);
  });

  group.appendChild(dd);
  openDropdown = dd;

  // Lazy probe.
  browser.runtime.sendMessage({ type: "probe", url: currentUrl, cookies_from_browser: "firefox" })
    .then((res) => {
      if (!dd.isConnected) return;
      const origItem = dd.querySelector('.dropdown-item[data-opt-id="original"]');
      if (!origItem) return;
      if (res && res.ok && res.formats) {
        let suffix;
        if (mode === "full") {
          const f = res.formats.full;
          suffix = `${f.video_codec} + ${f.audio_codec} .${f.merged_ext}`;
        } else if (mode === "video") {
          const f = res.formats.video_only;
          suffix = `${f.video_codec} .${f.ext}`;
        } else {
          const f = res.formats.audio_only;
          suffix = `${f.audio_codec} .${f.ext}`;
        }
        origItem.textContent = `Original (${suffix})`;
      } else {
        origItem.textContent = "Original (best codec)";
      }
    })
    .catch(() => {
      if (!dd.isConnected) return;
      const origItem = dd.querySelector('.dropdown-item[data-opt-id="original"]');
      if (origItem) origItem.textContent = "Original (best codec)";
    });
}

async function init() {
  try {
    const tabs = await browser.tabs.query({ active: true, currentWindow: true });
    const url = tabs[0] && tabs[0].url;
    if (!url || !isYouTubeUrl(url)) {
      $url.textContent = "(open a YouTube video)";
      setEnabled(false);
    } else {
      currentUrl = cleanYouTubeUrl(url);
      $url.textContent = currentUrl;
    }
  } catch (e) {
    $url.textContent = "(cannot read active tab)";
    setEnabled(false);
  }

  const health = await browser.runtime.sendMessage({ type: "health" });
  if (!health || !health.ok) {
    setStatus("down", "Server unreachable");
    setEnabled(false);
    showMessage("Start the server with: ytdlk serve   (or install autostart)", "error");
    return;
  }
  if (health.body && health.body.busy) {
    setStatus("busy", "Server busy");
    setEnabled(false);
    showMessage("Another download is already running.", "info");
    return;
  }
  setStatus("ok", `Ready · v${health.body.version}`);
}

async function trigger(mode, payload) {
  if (!currentUrl) return;
  hideMessage();
  setEnabled(false);

  const fullPayload = { url: currentUrl, mode, cookies_from_browser: "firefox", ...payload };
  const response = await browser.runtime.sendMessage({ type: "trigger-download", payload: fullPayload });

  if (response && response.ok) {
    showMessage("Progress window opened. You can close this popup.", "success");
    setTimeout(() => window.close(), 800);
  } else {
    setEnabled(true);
    showMessage((response && response.error) || "Failed to start download", "error");
  }
}

// Main button clicks → default = first FORMAT_OPTIONS entry (Original).
$mainBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    const mode = btn.dataset.mode;
    trigger(mode, FORMAT_OPTIONS[mode][0].payload);
  });
});

// Caret clicks → toggle dropdown.
$carets.forEach((btn) => {
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const mode = btn.dataset.mode;
    const group = btn.parentElement;
    const wasOpenForThis = openDropdown && openDropdown.parentElement === group;
    closeDropdown();
    if (!wasOpenForThis) makeDropdown(mode, group);
  });
});

// Outside click + Escape close dropdown.
document.addEventListener("click", (e) => {
  if (!openDropdown) return;
  if (!openDropdown.parentElement.contains(e.target)) closeDropdown();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeDropdown();
});

init();
