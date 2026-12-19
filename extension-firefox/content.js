/**
 * Content script for Centrifugue
 * Displays a floating download button and status indicator on YouTube pages
 */

let floatingButton = null;
let menuElement = null;
let statusElement = null;
let hideTimeout = null;
let selectedQuality = "fast";
let selectedGenre = "full";
let isMenuOpen = false;
let currentVideoUrl = null;
// A conversion is running in the native host
let jobActive = false;
// A start/queue request is in flight, so a second click would double-submit
let submitting = false;

// Check if we're on a YouTube video page
function isVideoPage() {
  return window.location.pathname === "/watch" &&
         new URLSearchParams(window.location.search).has("v");
}

function getCurrentVideoUrl() {
  if (isVideoPage()) {
    return window.location.href;
  }
  return null;
}

function getVideoTitle() {
  // Try different selectors for YouTube's video title
  const selectors = [
    "h1.ytd-video-primary-info-renderer yt-formatted-string",
    "h1.title yt-formatted-string",
    "#title h1 yt-formatted-string",
    "h1.ytd-watch-metadata yt-formatted-string"
  ];

  for (const selector of selectors) {
    const el = document.querySelector(selector);
    if (el && el.textContent) {
      return el.textContent.trim();
    }
  }

  // Fallback to document title
  return document.title.replace(" - YouTube", "").trim();
}

function injectStyles() {
  if (document.getElementById("centrifugue-styles")) return;

  const styles = document.createElement("style");
  styles.id = "centrifugue-styles";
  styles.textContent = `
    #centrifugue-floating-btn {
      position: fixed;
      bottom: 80px;
      right: 20px;
      width: 56px;
      height: 56px;
      border-radius: 50%;
      background: linear-gradient(135deg, #ff0000 0%, #cc0000 100%);
      color: white;
      border: none;
      cursor: pointer;
      box-shadow: 0 4px 12px rgba(0,0,0,0.3);
      z-index: 9998;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 24px;
      transition: transform 0.2s, box-shadow 0.2s;
    }
    #centrifugue-floating-btn:hover {
      transform: scale(1.1);
      box-shadow: 0 6px 16px rgba(0,0,0,0.4);
    }
    #centrifugue-floating-btn.processing {
      background: linear-gradient(135deg, #1565c0 0%, #0d47a1 100%);
      animation: centrifugue-pulse 2s ease-in-out infinite;
    }
    #centrifugue-floating-btn.hidden {
      display: none;
    }

    @keyframes centrifugue-pulse {
      0%, 100% { transform: scale(1); }
      50% { transform: scale(1.05); }
    }

    #centrifugue-menu {
      position: fixed;
      bottom: 150px;
      right: 20px;
      width: 320px;
      background: #1a1a1a;
      border-radius: 12px;
      box-shadow: 0 8px 32px rgba(0,0,0,0.5);
      z-index: 9999;
      opacity: 0;
      transform: translateY(20px) scale(0.95);
      transition: opacity 0.2s, transform 0.2s;
      pointer-events: none;
      overflow: hidden;
      /* Anchored at bottom: 150px and grown upward, so without a ceiling a
         long queue runs off the top of the viewport */
      max-height: calc(100vh - 170px);
      display: flex;
      flex-direction: column;
    }
    #centrifugue-menu.visible {
      opacity: 1;
      transform: translateY(0) scale(1);
      pointer-events: auto;
    }

    .centrifugue-menu-header {
      background: linear-gradient(135deg, #ff0000 0%, #cc0000 100%);
      padding: 14px 16px;
      color: white;
      flex: 0 0 auto;
    }
    .centrifugue-menu-title {
      font-weight: 600;
      font-size: 14px;
      margin-bottom: 4px;
    }
    .centrifugue-menu-subtitle {
      font-size: 11px;
      opacity: 0.85;
      line-height: 1.3;
      word-break: break-word;
    }

    .centrifugue-menu-body {
      padding: 16px;
      /* min-height: 0 lets this shrink below its content so it, rather than
         the menu, is what scrolls */
      flex: 1 1 auto;
      min-height: 0;
      overflow-y: auto;
      scrollbar-width: thin;
    }

    .centrifugue-menu-btn {
      width: 100%;
      padding: 12px 16px;
      border: none;
      border-radius: 8px;
      cursor: pointer;
      font-size: 14px;
      font-weight: 500;
      display: flex;
      align-items: center;
      gap: 10px;
      transition: background 0.2s;
      margin-bottom: 12px;
    }
    .centrifugue-menu-btn:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }

    #centrifugue-mp3-btn {
      background: #ff0000;
      color: white;
    }
    #centrifugue-mp3-btn:hover:not(:disabled) {
      background: #cc0000;
    }

    .centrifugue-section-title {
      font-size: 12px;
      color: #888;
      margin-bottom: 8px;
      font-weight: 500;
    }

    .centrifugue-options-row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 12px;
    }

    .centrifugue-option {
      flex: 1;
      padding: 10px 8px;
      border: 2px solid #333;
      border-radius: 8px;
      background: #222;
      color: #fff;
      cursor: pointer;
      text-align: center;
      transition: all 0.2s;
    }
    .centrifugue-option:hover {
      border-color: #555;
    }
    .centrifugue-option.selected {
      border-color: #9c27b0;
      background: rgba(156, 39, 176, 0.2);
    }
    .centrifugue-genre-option {
      flex: 1 1 calc(50% - 4px);
      box-sizing: border-box;
    }
    .centrifugue-genre-option.selected {
      border-color: #ff5722;
      background: rgba(255, 87, 34, 0.2);
    }
    .centrifugue-option-label {
      font-weight: 600;
      font-size: 12px;
    }
    .centrifugue-option-desc {
      font-size: 10px;
      color: #888;
      margin-top: 2px;
    }

    #centrifugue-stems-btn {
      background: #9c27b0;
      color: white;
      margin-bottom: 0;
    }
    #centrifugue-stems-btn:hover:not(:disabled) {
      background: #7b1fa2;
    }

    .centrifugue-menu-close {
      position: absolute;
      top: 10px;
      right: 10px;
      background: none;
      border: none;
      color: rgba(255,255,255,0.7);
      font-size: 20px;
      cursor: pointer;
      padding: 4px 8px;
      line-height: 1;
    }
    .centrifugue-menu-close:hover {
      color: #fff;
    }

    #centrifugue-status {
      position: fixed;
      bottom: 20px;
      right: 20px;
      background: #1a1a1a;
      color: #fff;
      padding: 12px 16px;
      border-radius: 8px;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      font-size: 13px;
      display: flex;
      align-items: center;
      gap: 10px;
      box-shadow: 0 4px 12px rgba(0,0,0,0.3);
      z-index: 9997;
      opacity: 0;
      transform: translateY(20px);
      transition: opacity 0.3s, transform 0.3s;
      max-width: 350px;
      pointer-events: none;
    }
    #centrifugue-status.visible {
      opacity: 1;
      transform: translateY(0);
      pointer-events: auto;
    }
    #centrifugue-status.downloading {
      background: #1565c0;
    }
    #centrifugue-status.success {
      background: #2e7d32;
    }
    #centrifugue-status.error {
      background: #c62828;
    }
    .centrifugue-status-icon {
      width: 20px;
      height: 20px;
      border-radius: 50%;
      flex-shrink: 0;
    }
    #centrifugue-status.downloading .centrifugue-status-icon {
      border: 2px solid rgba(255,255,255,0.3);
      border-top-color: #fff;
      animation: centrifugue-spin 1s linear infinite;
    }
    #centrifugue-status.success .centrifugue-status-icon::after {
      content: "\\2713";
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 14px;
    }
    #centrifugue-status.error .centrifugue-status-icon::after {
      content: "!";
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 14px;
      font-weight: bold;
    }
    .centrifugue-status-text {
      flex: 1;
      line-height: 1.4;
      white-space: pre-line;
    }
    .centrifugue-status-close {
      background: none;
      border: none;
      color: rgba(255,255,255,0.7);
      font-size: 18px;
      cursor: pointer;
      padding: 0 0 0 8px;
      line-height: 1;
    }
    .centrifugue-status-close:hover {
      color: #fff;
    }
    @keyframes centrifugue-spin {
      to { transform: rotate(360deg); }
    }

    .centrifugue-progress-section {
      background: #222;
      border-radius: 8px;
      padding: 12px;
      margin-bottom: 12px;
    }
    .centrifugue-progress-title {
      font-size: 12px;
      color: #fff;
      margin-bottom: 8px;
      word-break: break-word;
    }
    .centrifugue-progress-bar-container {
      height: 6px;
      background: #333;
      border-radius: 3px;
      overflow: hidden;
      margin-bottom: 6px;
    }
    .centrifugue-progress-bar {
      height: 100%;
      background: linear-gradient(90deg, #1565c0, #42a5f5);
      border-radius: 3px;
      transition: width 0.3s ease;
    }
    .centrifugue-progress-text {
      font-size: 11px;
      color: #888;
    }
    #centrifugue-cancel-btn {
      width: 100%;
      padding: 10px;
      background: #444;
      color: #fff;
      border: none;
      border-radius: 6px;
      cursor: pointer;
      font-size: 13px;
      margin-top: 8px;
    }
    #centrifugue-cancel-btn:hover {
      background: #555;
    }
  
  #centrifugue-queue { margin-top: 10px; }
  #centrifugue-queue { color: #fff; }
  #centrifugue-queue-list { max-height: 180px; overflow-y: auto; scrollbar-width: thin; }
  .centrifugue-queue-row { border: 1px solid rgba(255,255,255,0.15); border-radius: 6px; padding: 6px; margin-bottom: 6px; background: #222; }
  .centrifugue-queue-title { font-size: 11px; color: #fff; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .centrifugue-queue-meta { font-size: 10px; color: #bbb; margin-top: 2px; }
  .centrifugue-queue-actions { margin-top: 4px; display: flex; gap: 4px; }
  .centrifugue-queue-actions button { font-size: 10px; padding: 2px 6px; cursor: pointer; background: #444; color: #fff; border: none; border-radius: 4px; }
  .centrifugue-queue-actions button:hover:not(:disabled) { background: #555; }
  .centrifugue-queue-actions button:disabled { opacity: 0.5; cursor: default; }
  #centrifugue-queue .centrifugue-section-title { color: #888; }

  /* Fullscreen video: get the whole UI out of the way */
  body:fullscreen #centrifugue-floating-btn,
  body:fullscreen #centrifugue-menu,
  body:fullscreen #centrifugue-status,
  .centrifugue-hidden-fullscreen { display: none !important; }
`;
  document.head.appendChild(styles);
}

function createFloatingButton() {
  if (floatingButton) return floatingButton;

  injectStyles();

  floatingButton = document.createElement("button");
  floatingButton.id = "centrifugue-floating-btn";
  floatingButton.innerHTML = "🎵";
  floatingButton.title = "Download Audio";

  floatingButton.addEventListener("click", toggleMenu);

  document.body.appendChild(floatingButton);
  return floatingButton;
}

function createMenu() {
  if (menuElement) return menuElement;

  menuElement = document.createElement("div");
  menuElement.id = "centrifugue-menu";

  const videoTitle = getVideoTitle();
  const shortTitle = videoTitle.length > 50 ? videoTitle.substring(0, 47) + "..." : videoTitle;

  menuElement.innerHTML = `
    <div class="centrifugue-menu-header">
      <button class="centrifugue-menu-close">\u00D7</button>
      <div class="centrifugue-menu-title">Download Audio</div>
      <div class="centrifugue-menu-subtitle">${shortTitle}</div>
    </div>
    <div class="centrifugue-menu-body">
      <div id="centrifugue-progress-container" style="display: none;">
        <div class="centrifugue-progress-section">
          <div class="centrifugue-progress-title" id="centrifugue-progress-title">Processing...</div>
          <div class="centrifugue-progress-bar-container">
            <div class="centrifugue-progress-bar" id="centrifugue-progress-bar" style="width: 0%"></div>
          </div>
          <div class="centrifugue-progress-text" id="centrifugue-progress-text">Starting...</div>
        </div>
        <button id="centrifugue-cancel-btn">Cancel</button>
      </div>

      <div id="centrifugue-queue" style="display: none;">
        <div class="centrifugue-section-title">Queue</div>
        <div id="centrifugue-queue-list"></div>
      </div>

      <div id="centrifugue-download-options">
        <button class="centrifugue-menu-btn" id="centrifugue-mp3-btn">
          <span>🎵</span>
          Download MP3
        </button>

        <div class="centrifugue-section-title">Genre Mode</div>
        <div class="centrifugue-options-row">
          <div class="centrifugue-option centrifugue-genre-option selected" data-genre="full">
            <div class="centrifugue-option-label">Full</div>
            <div class="centrifugue-option-desc">4 stems</div>
          </div>
          <div class="centrifugue-option centrifugue-genre-option" data-genre="hiphop">
            <div class="centrifugue-option-label">Hip Hop</div>
            <div class="centrifugue-option-desc">Vocals + Beat</div>
          </div>
          <div class="centrifugue-option centrifugue-genre-option" data-genre="rock">
            <div class="centrifugue-option-label">Rock</div>
            <div class="centrifugue-option-desc">Vox/Drums/Bass</div>
          </div>
          <div class="centrifugue-option centrifugue-genre-option" data-genre="sixstem">
            <div class="centrifugue-option-label">6 Stems</div>
            <div class="centrifugue-option-desc">+ Guitar, Piano</div>
          </div>
        </div>

        <div class="centrifugue-section-title">Quality</div>
        <div class="centrifugue-options-row">
          <div class="centrifugue-option centrifugue-quality-option selected" data-quality="fast">
            <div class="centrifugue-option-label">Fast</div>
            <div class="centrifugue-option-desc">~2 min</div>
          </div>
          <div class="centrifugue-option centrifugue-quality-option" data-quality="balanced">
            <div class="centrifugue-option-label">Detailed</div>
            <div class="centrifugue-option-desc">~4 min</div>
          </div>
          <div class="centrifugue-option centrifugue-quality-option" data-quality="ultra">
            <div class="centrifugue-option-label">Ultra</div>
            <div class="centrifugue-option-desc">~10 min</div>
          </div>
        </div>

        <button class="centrifugue-menu-btn" id="centrifugue-stems-btn">
          <span>🎛️</span>
          <span id="centrifugue-stems-label">Download Stems</span>
        </button>
      </div>
    </div>
  `;

  // Event listeners
  menuElement.querySelector(".centrifugue-menu-close").addEventListener("click", closeMenu);
  menuElement.querySelector("#centrifugue-mp3-btn").addEventListener("click", downloadMP3);
  menuElement.querySelector("#centrifugue-stems-btn").addEventListener("click", downloadStems);
  menuElement.querySelector("#centrifugue-cancel-btn").addEventListener("click", cancelJob);

  // Genre options
  menuElement.querySelectorAll(".centrifugue-genre-option").forEach(option => {
    option.addEventListener("click", () => {
      menuElement.querySelectorAll(".centrifugue-genre-option").forEach(o => o.classList.remove("selected"));
      option.classList.add("selected");
      selectedGenre = option.dataset.genre;
    });
  });

  // Quality options
  menuElement.querySelectorAll(".centrifugue-quality-option").forEach(option => {
    option.addEventListener("click", () => {
      menuElement.querySelectorAll(".centrifugue-quality-option").forEach(o => o.classList.remove("selected"));
      option.classList.add("selected");
      selectedQuality = option.dataset.quality;
    });
  });

  // Close menu when clicking outside
  document.addEventListener("click", (e) => {
    if (isMenuOpen && !menuElement.contains(e.target) && e.target !== floatingButton) {
      closeMenu();
    }
  });

  document.body.appendChild(menuElement);
  return menuElement;
}

function toggleMenu() {
  if (!menuElement) {
    createMenu();
  }

  if (isMenuOpen) {
    closeMenu();
  } else {
    openMenu();
  }
}

function openMenu() {
  if (!menuElement) createMenu();

  // Update video title
  const videoTitle = getVideoTitle();
  const shortTitle = videoTitle.length > 50 ? videoTitle.substring(0, 47) + "..." : videoTitle;
  menuElement.querySelector(".centrifugue-menu-subtitle").textContent = shortTitle;

  // Check for active job
  checkActiveJob();

  menuElement.classList.add("visible");
  isMenuOpen = true;
}

function closeMenu() {
  if (menuElement) {
    menuElement.classList.remove("visible");
  }
  isMenuOpen = false;
}

async function checkActiveJob() {
  try {
    const response = await browser.runtime.sendMessage({ action: "get_progress" });

    const running = Boolean(response.stage &&
      ["downloading", "processing", "finalizing"].includes(response.stage));
    setButtonsDisabled(running);
    if (running) {
      // showProgressInMenu refreshes the queue panel itself
      showProgressInMenu(response);
    } else {
      hideProgressInMenu();
      // Nothing is running, but jobs may still be queued or finished
      refreshQueuePanel();
    }
  } catch (error) {
    hideProgressInMenu();
  }
}

function showProgressInMenu(progress) {
  if (!menuElement) return;

  const progressContainer = menuElement.querySelector("#centrifugue-progress-container");
  const progressTitle = menuElement.querySelector("#centrifugue-progress-title");
  const progressBar = menuElement.querySelector("#centrifugue-progress-bar");
  const progressText = menuElement.querySelector("#centrifugue-progress-text");

  // The download options deliberately stay on screen: that is what lets a
  // second song be queued behind the one running
  progressContainer.style.display = "block";

  const title = progress.video_title || "Processing";
  const shortTitle = title.length > 40 ? title.substring(0, 37) + "..." : title;
  const percent = progress.percent || 0;

  let stageText = "";
  switch (progress.stage) {
    case "downloading":
      stageText = "Downloading audio...";
      break;
    case "processing":
      stageText = progress.message || "Separating stems...";
      break;
    case "finalizing":
      stageText = "Organizing files...";
      break;
    default:
      stageText = "Processing...";
  }

  progressTitle.textContent = shortTitle;
  progressBar.style.width = `${percent}%`;
  progressText.textContent = `${percent}% - ${stageText}`;

  // Update floating button
  if (floatingButton) {
    floatingButton.classList.add("processing");
    floatingButton.innerHTML = `${percent}%`;
  }

  refreshQueuePanel();
}

function hideProgressInMenu() {
  if (!menuElement) return;

  const progressContainer = menuElement.querySelector("#centrifugue-progress-container");

  if (progressContainer) progressContainer.style.display = "none";

  // Reset floating button
  if (floatingButton) {
    floatingButton.classList.remove("processing");
    floatingButton.innerHTML = "🎵";
  }
}

function setButtonsDisabled(disabled) {
  jobActive = disabled;
  syncMenuButtons();
}

/**
 * Reflect the current state on the menu buttons.
 *
 * The stems button stays clickable while a job runs: the native host appends
 * the request to its queue instead of rejecting it. Only the label changes, so
 * the button always says what pressing it will actually do. MP3 has no queue
 * behind it, so it still waits its turn.
 */
function syncMenuButtons() {
  if (!menuElement) return;

  const mp3Btn = menuElement.querySelector("#centrifugue-mp3-btn");
  const stemsBtn = menuElement.querySelector("#centrifugue-stems-btn");
  const stemsLabel = menuElement.querySelector("#centrifugue-stems-label");

  if (mp3Btn) mp3Btn.disabled = jobActive || submitting;
  if (stemsBtn) stemsBtn.disabled = submitting;
  if (stemsLabel) {
    stemsLabel.textContent = jobActive ? "Add to Queue" : "Download Stems";
  }
}

async function downloadMP3() {
  currentVideoUrl = getCurrentVideoUrl();
  if (!currentVideoUrl) {
    showStatus("No YouTube video found", "error");
    return;
  }

  setButtonsDisabled(true);
  showStatus("Downloading MP3...", "downloading");

  try {
    const response = await browser.runtime.sendMessage({
      action: "download_mp3",
      url: currentVideoUrl
    });

    if (response.success) {
      showStatus(`Downloaded: ${response.filename}`, "success", true);
    } else {
      showStatus(`Error: ${response.error}`, "error", true);
    }
    setButtonsDisabled(false);
  } catch (error) {
    console.error("MP3 download error:", error);
    showStatus(`Error: ${error.message}`, "error", true);
    setButtonsDisabled(false);
  }
}

async function downloadStems() {
  currentVideoUrl = getCurrentVideoUrl();
  if (!currentVideoUrl) {
    showStatus("No YouTube video found", "error");
    return;
  }
  if (submitting) return;

  submitting = true;
  syncMenuButtons();
  const queueing = jobActive;
  showStatus(queueing ? "Adding to queue..." : "Starting stem separation...",
             "downloading");

  try {
    const response = await browser.runtime.sendMessage({
      action: "download_stems",
      url: currentVideoUrl,
      quality: selectedQuality,
      genre: selectedGenre
    });

    if (response.success) {
      if (response.queued) {
        // Another job holds the slot. Leave its progress display alone -- this
        // one is only waiting, and the queue panel shows where it sits.
        showStatus(`Queued: ${response.video_title || "stems"}`, "success", true);
        refreshQueuePanel();
      } else {
        setButtonsDisabled(true);
        showProgressInMenu({
          stage: "downloading",
          video_title: response.video_title,
          percent: 0
        });
      }
    } else {
      showStatus(`Error: ${response.error}`, "error", true);
    }
  } catch (error) {
    console.error("Stems download error:", error);
    showStatus(`Error: ${error.message}`, "error", true);
  } finally {
    submitting = false;
    syncMenuButtons();
  }
}

async function cancelJob() {
  try {
    const response = await browser.runtime.sendMessage({ action: "cancel_job" });
    if (response.success) {
      hideProgressInMenu();
      setButtonsDisabled(false);
      showStatus("Job cancelled", "idle", true);
    } else {
      showStatus(`Cancel failed: ${response.error}`, "error", true);
    }
  } catch (error) {
    console.error("Cancel error:", error);
    showStatus(`Error: ${error.message}`, "error", true);
  }
}

function createStatusElement() {
  if (statusElement) return statusElement;

  statusElement = document.createElement("div");
  statusElement.id = "centrifugue-status";

  const iconEl = document.createElement("div");
  iconEl.className = "centrifugue-status-icon";

  const textEl = document.createElement("div");
  textEl.className = "centrifugue-status-text";
  textEl.textContent = "Ready";

  const closeBtn = document.createElement("button");
  closeBtn.className = "centrifugue-status-close";
  closeBtn.textContent = "\u00D7";
  closeBtn.addEventListener("click", hideStatus);

  statusElement.appendChild(iconEl);
  statusElement.appendChild(textEl);
  statusElement.appendChild(closeBtn);

  document.body.appendChild(statusElement);
  return statusElement;
}

function showStatus(message, type = "downloading", autoHide = false) {
  const el = createStatusElement();

  if (hideTimeout) {
    clearTimeout(hideTimeout);
    hideTimeout = null;
  }

  el.className = `visible ${type}`;
  el.querySelector(".centrifugue-status-text").textContent = message;

  if (autoHide && (type === "success" || type === "error" || type === "idle")) {
    hideTimeout = setTimeout(hideStatus, 5000);
  }
}

function hideStatus() {
  if (statusElement) {
    statusElement.classList.remove("visible");
  }
}

// Listen for messages from background script
browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "status_update") {
    const { status, text, progress, autoHide } = message;

    if (status === "hidden" || status === "idle") {
      hideStatus();
      hideProgressInMenu();
      setButtonsDisabled(false);
    } else if (status === "downloading") {
      // Update menu progress if it's open
      if (isMenuOpen && menuElement) {
        showProgressInMenu({
          stage: "processing",
          message: text,
          percent: progress || 0
        });
      }

      // Update floating button
      if (floatingButton) {
        floatingButton.classList.add("processing");
        if (progress !== null && progress !== undefined) {
          floatingButton.innerHTML = `${progress}%`;
        }
      }
    } else if (status === "success" || status === "error") {
      showStatus(text, status, autoHide);
      hideProgressInMenu();
      setButtonsDisabled(false);

      if (floatingButton) {
        floatingButton.classList.remove("processing");
        floatingButton.innerHTML = "🎵";
      }
    }
  }
  return false;
});

// Initialize when on a video page
function initialize() {
  if (isVideoPage()) {
    injectStyles();
    createFloatingButton();

    // Check if there's an active download
    browser.runtime.sendMessage({ action: "check_status" })
      .then(response => {
        if (response.stage && ["downloading", "processing", "finalizing"].includes(response.stage)) {
          if (floatingButton) {
            floatingButton.classList.add("processing");
            floatingButton.innerHTML = `${response.percent || 0}%`;
          }
        }
      })
      .catch(() => {});
  } else {
    // Remove floating button if not on video page
    if (floatingButton) {
      floatingButton.remove();
      floatingButton = null;
    }
    if (menuElement) {
      menuElement.remove();
      menuElement = null;
    }
  }
}

// Handle YouTube's SPA navigation
let lastUrl = location.href;
new MutationObserver(() => {
  const url = location.href;
  if (url !== lastUrl) {
    lastUrl = url;
    // Small delay to let YouTube update the DOM
    setTimeout(initialize, 500);
  }
}).observe(document, { subtree: true, childList: true });

// Initial setup
initialize();

console.log("Centrifugue content script loaded");

const CENTRIFUGUE_STATUS_LABEL = {
  queued: "Queued", running: "Running", paused: "Paused",
  complete: "Done", error: "Failed", cancelled: "Cancelled",
};

async function refreshQueuePanel() {
  const container = document.getElementById("centrifugue-queue");
  const list = document.getElementById("centrifugue-queue-list");
  if (!container || !list) return;

  let response;
  try {
    response = await browser.runtime.sendMessage({ action: "get_queue" });
  } catch (error) {
    return;
  }
  if (!response || !response.success) return;

  const jobs = response.jobs || [];
  container.style.display = jobs.length ? "block" : "none";
  list.textContent = "";

  for (const job of jobs) {
    const progress = job.progress || {};
    const row = document.createElement("div");
    row.className = "centrifugue-queue-row";

    const title = document.createElement("div");
    title.className = "centrifugue-queue-title";
    title.textContent = job.title;
    row.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "centrifugue-queue-meta";
    meta.textContent =
      `${CENTRIFUGUE_STATUS_LABEL[job.status] || job.status}` +
      (job.status === "running" && progress.percent != null
        ? ` - ${progress.percent}%` : "");
    row.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "centrifugue-queue-actions";
    if (job.status === "running" || job.status === "queued") {
      actions.appendChild(makeQueueButton("Pause", "pause_job", job.job_id));
    }
    if (job.status === "paused") {
      actions.appendChild(makeQueueButton("Resume", "resume_job", job.job_id));
    }
    actions.appendChild(makeQueueButton("Remove", "remove_job", job.job_id));
    row.appendChild(actions);

    list.appendChild(row);
  }
}

function makeQueueButton(label, action, jobId) {
  const button = document.createElement("button");
  button.textContent = label;
  button.addEventListener("click", async (event) => {
    event.stopPropagation();
    button.disabled = true;
    try {
      await browser.runtime.sendMessage({ action, job_id: jobId });
    } catch (error) {
      // A failed control action must not break the panel
    }
    await refreshQueuePanel();
  });
  return button;
}


// YouTube fullscreen should not have our UI floating over the video. The
// :fullscreen CSS rule covers the usual case; this also handles YouTube's
// own fullscreen handling, which does not always put body in :fullscreen.
function centrifugueIsFullscreen() {
  return Boolean(document.fullscreenElement || document.webkitFullscreenElement);
}

function updateFullscreenVisibility() {
  const hidden = centrifugueIsFullscreen();
  for (const el of [floatingButton, menuElement, statusElement]) {
    if (el) el.classList.toggle("centrifugue-hidden-fullscreen", hidden);
  }
  if (hidden && isMenuOpen) {
    closeMenu();
  }
}

document.addEventListener("fullscreenchange", updateFullscreenVisibility);
document.addEventListener("webkitfullscreenchange", updateFullscreenVisibility);
