"use strict";

const $ = (id) => document.getElementById(id);

const ui = {
  searchInput: $("searchInput"),
  searchBtn: $("searchBtn"),
  hint: $("hint"),
  formatGroup: $("formatGroup"),
  qualityRow: $("qualityRow"),
  qualitySelect: $("qualitySelect"),
  folderPath: $("folderPath"),
  chooseFolderBtn: $("chooseFolderBtn"),
  videoCard: $("videoCard"),
  thumb: $("thumb"),
  thumbFallback: $("thumbFallback"),
  duration: $("duration"),
  videoTitle: $("videoTitle"),
  videoUploader: $("videoUploader"),
  available: $("available"),
  progressCard: $("progressCard"),
  statusText: $("statusText"),
  percentText: $("percentText"),
  barFill: $("barFill"),
  speedText: $("speedText"),
  etaText: $("etaText"),
  cancelBtn: $("cancelBtn"),
  errorText: $("errorText"),
  engineInfo: $("engineInfo"),
  openFolderBtn: $("openFolderBtn"),
};

const DEFAULT_HINT =
  "Search, click a video in the YouTube window, and it downloads here.";

const state = {
  busy: false,
  settings: { format: "mp4", quality: "1080", folder: "" },
};

let api = null;
let pendingSave = Promise.resolve();

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  try {
    api = await apiReady();
    const info = await api.get_state();
    applySettings(info.settings || {});
    renderEngineInfo(info.engines || {});
    ui.searchBtn.disabled = false;
  } catch (err) {
    showError("Could not start yt-download-local: " + errText(err));
  }
  ui.searchInput.focus();
});

function apiReady(timeoutMs = 10000) {
  return new Promise((resolve, reject) => {
    const startedAt = Date.now();
    let timer = null;

    const findApi = () => {
      const bridge = window.pywebview && window.pywebview.api;
      return bridge && typeof bridge.get_state === "function" ? bridge : null;
    };

    const stopPolling = () => {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    };

    const check = () => {
      const ready = findApi();
      if (ready) {
        stopPolling();
        resolve(ready);
        return true;
      }
      if (Date.now() - startedAt >= timeoutMs) {
        stopPolling();
        reject(
          new Error(
            "The app backend did not finish loading. Close and reopen yt-download-local."
          )
        );
        return true;
      }
      return false;
    };

    if (check()) return;
    timer = setInterval(check, 50);
  });
}

function bindEvents() {
  ui.searchBtn.addEventListener("click", startSearch);
  ui.searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") startSearch();
  });

  ui.formatGroup.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-format]");
    if (!button || state.busy) return;
    const format = button.dataset.format;
    if (format === state.settings.format) return;
    applyFormat(format);
    saveSetting("format", format);
  });

  ui.qualitySelect.addEventListener("change", () => {
    saveSetting("quality", ui.qualitySelect.value);
  });

  ui.chooseFolderBtn.addEventListener("click", chooseFolder);
  ui.cancelBtn.addEventListener("click", async () => {
    try {
      await api.cancel();
    } catch (err) {
      showError(errText(err));
    }
  });
  ui.openFolderBtn.addEventListener("click", async () => {
    try {
      const opened = await api.open_folder();
      if (!opened) showError("Couldn't open the download folder.");
    } catch (err) {
      showError(errText(err));
    }
  });
  ui.thumb.addEventListener("error", () => {
    ui.thumb.classList.add("hidden");
    ui.thumb.removeAttribute("src");
    ui.thumbFallback.classList.remove("hidden");
  });
}

function applySettings(settings) {
  state.settings = Object.assign({}, state.settings, settings);
  applyFormat(state.settings.format || "mp4");
  ui.qualitySelect.value = state.settings.quality || "best";
  setFolder(state.settings.folder || "");
}

function applyFormat(format) {
  state.settings.format = format;
  const isMp3 = format === "mp3";
  ui.formatGroup.querySelectorAll("button[data-format]").forEach((button) => {
    button.classList.toggle("active", button.dataset.format === format);
  });
  ui.qualityRow.classList.toggle("disabled", isMp3);
  ui.qualitySelect.disabled = isMp3 || state.busy;
  ui.qualityRow.title = isMp3
    ? "MP3 downloads always use the best available audio."
    : "";
}

function setFolder(folder) {
  state.settings.folder = folder || "";
  ui.folderPath.textContent = shortenPath(folder) || "Choose a folder…";
  ui.folderPath.title = folder || "";
}

function shortenPath(path) {
  if (!path) return "";
  return path.length > 46 ? "…" + path.slice(-45) : path;
}

function saveSetting(key, value) {
  state.settings[key] = value;
  pendingSave = api
    .set_setting(key, value)
    .then((saved) => {
      if (saved === false) showError("That setting is not supported.");
    })
    .catch((err) => {
      showError("Could not save the setting: " + errText(err));
    });
}

async function chooseFolder() {
  if (state.busy) return;
  try {
    const folder = await api.choose_folder();
    if (folder) setFolder(folder);
  } catch (err) {
    showError("Could not open the folder picker: " + errText(err));
  }
}

async function startSearch() {
  if (state.busy || !api) return;
  const query = ui.searchInput.value.trim();
  if (!query) {
    ui.searchInput.focus();
    return;
  }

  clearError();
  ui.searchBtn.disabled = true;
  try {
    // Make sure a just-changed quality/format reached the backend first.
    await pendingSave;
    const result = await api.search(query);
    if (!result || !result.ok) {
      showError((result && result.error) || "Search failed.");
      return;
    }
    if (result.mode === "video") {
      ui.searchInput.value = "";
      ui.searchInput.blur();
    } else {
      setHint("YouTube is open — click any video there to start the download.");
    }
  } catch (err) {
    showError("Search failed: " + errText(err));
  } finally {
    ui.searchBtn.disabled = state.busy;
  }
}

function setBusy(busy) {
  state.busy = busy;
  ui.searchBtn.disabled = busy || !api;
  ui.searchInput.disabled = busy;
  ui.chooseFolderBtn.disabled = busy;
  ui.qualitySelect.disabled = busy || state.settings.format === "mp3";
  ui.formatGroup.querySelectorAll("button[data-format]").forEach((button) => {
    button.disabled = busy;
  });
  ui.cancelBtn.classList.toggle("hidden", !busy);
  if (!busy) ui.searchInput.focus();
}

window.handleEvent = function handleEvent(event) {
  const type = event && event.type;
  const data = (event && event.data) || {};

  if (type === "metadata") {
    onMetadata(data);
  } else if (type === "status") {
    onStatus(data.text || "");
  } else if (type === "progress") {
    onProgress(data);
  } else if (type === "done") {
    onDone(data);
  } else if (type === "cancelled") {
    onCancelled();
  } else if (type === "error") {
    onError(data.message || "The download failed.");
  }
};

function onStatus(text) {
  if (!state.busy) {
    clearError();
    resetProgressCard();
    ui.progressCard.classList.remove("hidden");
    ui.openFolderBtn.classList.add("hidden");
    setBusy(true);
  }
  ui.statusText.textContent = text;
}

function onMetadata(meta) {
  clearError();
  setBusy(true);

  ui.videoCard.classList.remove("hidden");
  ui.videoTitle.textContent = meta.title || "Unknown video";
  ui.videoUploader.textContent = meta.uploader || "";

  ui.duration.textContent = meta.duration ? formatTime(meta.duration) : "";
  ui.duration.classList.toggle("hidden", !meta.duration);

  if (meta.thumbnail) {
    ui.thumbFallback.classList.add("hidden");
    ui.thumb.classList.remove("hidden");
    ui.thumb.src = String(meta.thumbnail).replace(/^http:/, "https:");
  } else {
    ui.thumb.classList.add("hidden");
    ui.thumb.removeAttribute("src");
    ui.thumbFallback.classList.remove("hidden");
  }

  ui.available.textContent = describeFormat(meta);
}

function describeFormat(meta) {
  const heights = Array.isArray(meta.heights) ? meta.heights : [];
  const bits = [];

  if (meta.format === "mp3") {
    bits.push("Audio only → MP3");
  } else if (meta.target_height) {
    const requested =
      meta.requested_quality === "best"
        ? null
        : Number(meta.requested_quality);
    if (requested && meta.target_height < requested) {
      bits.push(
        `Requested ${requested}p — this video maxes out at ${meta.target_height}p`
      );
    } else if (!requested) {
      bits.push(`Best available: ${meta.target_height}p`);
    } else {
      bits.push(`Will download ${meta.target_height}p`);
    }
  }

  if (heights.length) {
    bits.push("Available: " + heights.map((height) => height + "p").join(" · "));
  }
  return bits.join("  •  ");
}

function onProgress(data) {
  if (data.percent !== null && data.percent !== undefined) {
    const percent = Math.max(0, Math.min(100, data.percent));
    ui.barFill.style.width = percent + "%";
    ui.percentText.textContent =
      percent >= 10 ? Math.round(percent) + "%" : percent.toFixed(1) + "%";
  } else {
    ui.percentText.textContent = "";
  }

  ui.speedText.textContent = data.speed
    ? formatBytes(data.speed) + "/s"
    : "";
  ui.etaText.textContent = Number.isFinite(data.eta)
    ? "ETA " + formatTime(data.eta)
    : "";
}

function onDone(data) {
  setBusy(false);
  ui.progressCard.classList.remove("hidden");
  ui.progressCard.classList.add("done");
  ui.barFill.style.width = "100%";
  ui.percentText.textContent = "100%";
  ui.speedText.textContent = "";
  ui.etaText.textContent = "";
  const folder = data.folder || state.settings.folder;
  ui.statusText.textContent = "Done — saved to " + shortenPath(folder);
  ui.openFolderBtn.classList.remove("hidden");
  setHint("Download finished. Search for another video whenever you're ready.");
}

function onCancelled() {
  setBusy(false);
  resetProgressCard();
  ui.videoCard.classList.add("hidden");
  ui.statusText.textContent = "Cancelled.";
  ui.progressCard.classList.remove("hidden");
  setHint("Download cancelled. Search again when you're ready.");
}

function onError(message) {
  setBusy(false);
  ui.progressCard.classList.add("hidden");
  ui.videoCard.classList.add("hidden");
  showError(message);
}

function resetProgressCard() {
  ui.progressCard.classList.remove("done");
  ui.barFill.style.width = "0%";
  ui.percentText.textContent = "";
  ui.speedText.textContent = "";
  ui.etaText.textContent = "";
}

function renderEngineInfo(engines) {
  const parts = ["yt-dlp " + (engines.ytdlp || "?")];
  parts.push(engines.ffmpeg ? "ffmpeg ready" : "ffmpeg missing");
  ui.engineInfo.textContent = parts.join("  ·  ");
  if (!engines.ffmpeg) {
    showError(
      "ffmpeg was not found on PATH — MP4 merging and MP3 conversion need it."
    );
  }
}

function setHint(text) {
  ui.hint.textContent = text || DEFAULT_HINT;
}

function showError(message) {
  ui.errorText.textContent = message;
  ui.errorText.classList.remove("hidden");
}

function clearError() {
  ui.errorText.textContent = "";
  ui.errorText.classList.add("hidden");
}

function errText(err) {
  if (err && typeof err === "object" && "message" in err) return err.message;
  return String(err);
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  const rounded =
    value >= 10 || index === 0 ? Math.round(value) : value.toFixed(1);
  return rounded + " " + units[index];
}

function formatTime(seconds) {
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hours
    ? `${hours}:${pad(minutes)}:${pad(secs)}`
    : `${minutes}:${pad(secs)}`;
}
