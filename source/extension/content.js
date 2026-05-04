"use strict";

// Injects three "trigger" buttons into the YouTube page (next to Like / Share).
// Clicking a button asks the background to start a download and open the
// dedicated progress popup window. The buttons themselves stay simple: they
// just briefly show a "..." state then return to idle.
//
// Injection strategy (YouTube is a SPA, so this is non-trivial):
//   - tryInject() is idempotent and cheap (single querySelector on success path)
//   - On cold load, the actions DOM may not exist yet at document_idle. We attach
//     a MutationObserver that calls tryInject() on every mutation until it
//     succeeds, then disconnects (no idle CPU cost).
//   - Backup setTimeout retries (1 / 3 / 6 s) in case the observer misses
//     something on a very slow load.
//   - On YouTube SPA navigations (between videos), the `yt-navigate-finish`
//     event fires. We reset and re-bootstrap.
//   - We deliberately do NOT debounce the observer: YouTube mutates the DOM
//     constantly (comments, suggestions, ads), so a 500 ms debounce would
//     never fire. tryInject() is cheap enough to call on every mutation.

(function () {
  if (typeof browser === "undefined") {
    // eslint-disable-next-line no-var, no-global-assign
    var browser = chrome;
  }

  const NS = "ytdlk";
  const ANCHOR_SELECTORS = [
    "ytd-watch-metadata #actions #top-level-buttons-computed",
    "ytd-watch-metadata #actions #menu",
    "ytd-watch-metadata #actions",
    "#above-the-fold #top-row #actions",
    "ytd-menu-renderer.ytd-watch-metadata",
  ];

  const MODES = [
    { mode: "full",  label: "Full",  title: "Download video + audio",         icon: "⬇" },
    { mode: "video", label: "Video", title: "Download video only (no audio)", icon: "🎬" },
    { mode: "audio", label: "Audio", title: "Download audio only",            icon: "🎵" },
  ];

  // ---------- helpers ----------

  function isWatchPage() {
    // /watch?v=..., /shorts/<id>
    return /^\/(watch|shorts)/.test(location.pathname);
  }

  function findAnchor() {
    for (const sel of ANCHOR_SELECTORS) {
      const el = document.querySelector(sel);
      if (el) return el;
    }
    return null;
  }

  function alreadyInjected() {
    return !!document.querySelector(`.${NS}-bar`);
  }

  function showToast(message, kind) {
    let toast = document.getElementById(`${NS}-toast`);
    if (toast) toast.remove();
    toast = document.createElement("div");
    toast.id = `${NS}-toast`;
    toast.className = `${NS}-toast ${NS}-toast-${kind || "info"}`;
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => { if (toast.parentNode) toast.remove(); }, 5000);
  }

  function setBtnState(btn, state, label) {
    btn.classList.remove(`${NS}-loading`, `${NS}-success`, `${NS}-error`);
    if (state === "loading") btn.classList.add(`${NS}-loading`);
    if (state === "success") btn.classList.add(`${NS}-success`);
    if (state === "error")   btn.classList.add(`${NS}-error`);
    if (label !== undefined) btn.querySelector(`.${NS}-btn-label`).textContent = label;
    btn.disabled = state === "loading";
  }

  function resetBtn(btn) {
    setBtnState(btn, "idle", btn.dataset.origLabel);
  }

  function currentVideoUrl() {
    return window.location.href.split("&list=")[0].split("&index=")[0];
  }

  // ---------- click handler ----------

  async function triggerDownload(btn, mode) {
    const url = currentVideoUrl();
    setBtnState(btn, "loading", "Opening...");

    let response;
    try {
      response = await browser.runtime.sendMessage({
        type: "trigger-download",
        payload: { url, mode, cookies_from_browser: "firefox" },
      });
    } catch (e) {
      setBtnState(btn, "error", "Err");
      showToast(`Cannot reach extension background: ${e}`, "error");
      setTimeout(() => resetBtn(btn), 4000);
      return;
    }

    if (response && response.ok) {
      // Progress window has been opened. Reset the button immediately so the
      // user can start another download in another tab if they want.
      setBtnState(btn, "success", "Opened");
      setTimeout(() => resetBtn(btn), 1500);
    } else {
      const msg = (response && response.error) || "Unknown error";
      setBtnState(btn, "error", "Err");
      showToast(msg, "error");
      setTimeout(() => resetBtn(btn), 4500);
    }
  }

  // ---------- injection ----------

  function makeButton(spec) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `${NS}-btn`;
    btn.title = spec.title;
    btn.dataset.origLabel = `${spec.icon} ${spec.label}`;
    const label = document.createElement("span");
    label.className = `${NS}-btn-label`;
    label.textContent = `${spec.icon} ${spec.label}`;
    btn.appendChild(label);
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      triggerDownload(btn, spec.mode);
    });
    return btn;
  }

  function buildBar(anchor) {
    const bar = document.createElement("div");
    bar.className = `${NS}-bar`;
    bar.dataset[`${NS}Injected`] = "1";
    MODES.forEach((spec) => bar.appendChild(makeButton(spec)));
    anchor.appendChild(bar);
  }

  // Returns true when there is nothing more to do (injected, or not a watch page).
  // Returns false when we should keep trying (watch page but anchor not ready).
  function tryInject() {
    if (!isWatchPage()) return true;
    if (alreadyInjected()) return true;
    const anchor = findAnchor();
    if (!anchor) return false;
    buildBar(anchor);
    return true;
  }

  // ---------- bootstrap ----------

  let observer = null;

  function startObserver() {
    if (observer) return;
    observer = new MutationObserver(() => {
      if (tryInject()) {
        observer.disconnect();
        observer = null;
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  }

  function stopObserver() {
    if (observer) {
      observer.disconnect();
      observer = null;
    }
  }

  function bootstrap() {
    if (!tryInject()) startObserver();
  }

  // Initial attempt
  bootstrap();

  // Backup retries in case the observer misses the moment (slow cold loads,
  // network throttling, extension blocker warming up, etc.)
  setTimeout(bootstrap, 1000);
  setTimeout(bootstrap, 3000);
  setTimeout(bootstrap, 6000);

  // YouTube SPA navigation. Fires after the new page is rendered.
  window.addEventListener("yt-navigate-finish", () => {
    stopObserver();
    // The actions DOM may need a tick to settle on the new video.
    setTimeout(bootstrap, 100);
    setTimeout(bootstrap, 600);
    setTimeout(bootstrap, 2000);
  });

  // Failsafe: in case yt-navigate-finish ever stops firing or some edge case
  // slips through (e.g. opening a /watch link in a tab that started on /home).
  // bootstrap() is a no-op when already injected, so this is essentially free.
  setInterval(bootstrap, 1500);
})();
