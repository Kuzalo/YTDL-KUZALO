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
    { mode: "full",  label: "Full",       title: "Download video + audio",         icon: "⬇" },
    { mode: "video", label: "Video-only", title: "Download video only (no audio)", icon: "🎬" },
    { mode: "audio", label: "Audio-only", title: "Download audio only",            icon: "🎵" },
  ];

  // Static format options per mode. The "Original" item label is augmented at
  // dropdown-open time with the probed codec/extension.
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

  async function triggerDownload(btn, mode, extraPayload) {
    const url = currentVideoUrl();
    setBtnState(btn, "loading", "Opening...");

    const payload = {
      url,
      mode,
      cookies_from_browser: "firefox",
      ...(extraPayload || {}),
    };

    let response;
    try {
      response = await browser.runtime.sendMessage({ type: "trigger-download", payload });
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

  let openDropdown = null;

  function closeOpenDropdown() {
    if (openDropdown) {
      openDropdown.remove();
      openDropdown = null;
    }
  }

  function makeDropdown(spec, anchorGroup) {
    const dd = document.createElement("div");
    dd.className = `${NS}-dropdown`;
    dd.setAttribute("role", "menu");

    FORMAT_OPTIONS[spec.mode].forEach((opt) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = `${NS}-dropdown-item`;
      item.dataset.optId = opt.id;
      item.setAttribute("role", "menuitem");
      // Initial label; "Original" gets a spinner that gets replaced when probe resolves.
      // Built via createElement (not innerHTML) so AMO validator stays clean —
      // even though inputs are static today, manual DOM keeps it future-proof.
      if (opt.id === "original") {
        item.textContent = `${opt.label} `;
        const spinner = document.createElement("span");
        spinner.className = `${NS}-spinner`;
        spinner.textContent = "⚙";
        item.appendChild(spinner);
      } else {
        item.textContent = opt.label;
      }
      item.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const mainBtn = anchorGroup.querySelector(`.${NS}-btn-main`);
        closeOpenDropdown();
        triggerDownload(mainBtn, spec.mode, opt.payload);
      });
      dd.appendChild(item);
    });

    anchorGroup.appendChild(dd);
    openDropdown = dd;

    // Probe lazily and update the "Original" label when it resolves.
    const url = currentVideoUrl();
    browser.runtime.sendMessage({ type: "probe", url, cookies_from_browser: "firefox" })
      .then((res) => {
        // Dropdown may have closed before the probe resolved.
        if (!dd.isConnected) return;
        const origItem = dd.querySelector(`.${NS}-dropdown-item[data-opt-id="original"]`);
        if (!origItem) return;
        if (res && res.ok && res.formats) {
          let suffix;
          if (spec.mode === "full") {
            const f = res.formats.full;
            suffix = `${f.video_codec} + ${f.audio_codec} .${f.merged_ext}`;
          } else if (spec.mode === "video") {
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
        const origItem = dd.querySelector(`.${NS}-dropdown-item[data-opt-id="original"]`);
        if (origItem) origItem.textContent = "Original (best codec)";
      });
  }

  function makeButtonGroup(spec) {
    const group = document.createElement("div");
    group.className = `${NS}-btn-group`;

    const main = document.createElement("button");
    main.type = "button";
    main.className = `${NS}-btn ${NS}-btn-main`;
    main.title = spec.title;
    main.dataset.origLabel = `${spec.icon} ${spec.label}`;
    const label = document.createElement("span");
    label.className = `${NS}-btn-label`;
    label.textContent = `${spec.icon} ${spec.label}`;
    main.appendChild(label);
    main.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      closeOpenDropdown();
      // Default click = first option of the mode (by convention, "original").
      triggerDownload(main, spec.mode, FORMAT_OPTIONS[spec.mode][0].payload);
    });
    group.appendChild(main);

    const caret = document.createElement("button");
    caret.type = "button";
    caret.className = `${NS}-caret`;
    caret.title = "Choose format";
    caret.textContent = "▾";
    caret.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const wasOpenForThis = openDropdown && openDropdown.parentElement === group;
      closeOpenDropdown();
      if (!wasOpenForThis) makeDropdown(spec, group);
    });
    group.appendChild(caret);

    return group;
  }

  function buildBar(anchor) {
    const bar = document.createElement("div");
    bar.className = `${NS}-bar`;
    bar.dataset[`${NS}Injected`] = "1";
    MODES.forEach((spec) => bar.appendChild(makeButtonGroup(spec)));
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

  // Outside-click and Escape close any open dropdown.
  document.addEventListener("click", (e) => {
    if (!openDropdown) return;
    if (!openDropdown.parentElement.contains(e.target)) closeOpenDropdown();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeOpenDropdown();
  });
})();
