"""lil yt downloader - local YouTube search-and-download GUI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import webview
import yt_dlp

from downloader import (
    OUTPUT_FORMATS,
    QUALITY_OPTIONS,
    DownloadJob,
    normalize_video_url,
    search_url,
    youtube_page_url,
)

APP_DIR = Path(__file__).resolve().parent
UI_INDEX = APP_DIR / "ui" / "index.html"
CONFIG_PATH = APP_DIR / "config.json"
STORAGE_DIR = APP_DIR / ".webview"

MAIN_TITLE = "lil yt downloader"
BROWSER_TITLE = "Pick a video - YouTube"

DEFAULT_SETTINGS: dict[str, str] = {
    "format": "mp4",
    "quality": "1080",
    "folder": str(Path.home() / "Downloads"),
}

LOADING_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  html, body { height: 100%; margin: 0; }
  body {
    display: grid;
    place-items: center;
    background: #0f0f0f;
    color: #8f97a6;
    font: 13px "Segoe UI", system-ui, sans-serif;
  }
</style>
</head>
<body>Opening YouTube…</body>
</html>
"""

HOOK_JS = r"""
(function () {
  if (window.__lilYtHook) return;
  window.__lilYtHook = true;

  var VIDEO_URLS = [
    /^https?:\/\/(www\.|m\.)?youtube\.com\/watch\?/i,
    /^https?:\/\/youtu\.be\//i,
    /^https?:\/\/(www\.|m\.)?youtube\.com\/shorts\//i,
    /^https?:\/\/(www\.|m\.)?youtube\.com\/live\//i,
    /^https?:\/\/(www\.|m\.)?youtube\.com\/embed\//i
  ];

  function isVideoUrl(url) {
    for (var i = 0; i < VIDEO_URLS.length; i += 1) {
      if (VIDEO_URLS[i].test(url)) return true;
    }
    return false;
  }

  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;

    var node = event.target;
    var anchor = node && node.closest ? node.closest("a[href]") : null;
    if (!anchor) return;

    var url;
    try {
      url = new URL(anchor.href, location.href).href;
    } catch (err) {
      return;
    }
    if (!isVideoUrl(url)) return;

    event.preventDefault();
    event.stopPropagation();
    if (window.pywebview && window.pywebview.api && window.pywebview.api.video_clicked) {
      window.pywebview.api.video_clicked(url);
    }
  }, true);

  if (!document.getElementById("lil-yt-banner")) {
    var banner = document.createElement("div");
    banner.id = "lil-yt-banner";
    banner.textContent = "Click a video to download it";
    banner.style.cssText = [
      "position:fixed",
      "top:14px",
      "right:14px",
      "z-index:2147483647",
      "background:#ff4b3e",
      "color:#fff",
      "font:600 13px/1 'Segoe UI',system-ui,sans-serif",
      "padding:10px 14px",
      "border-radius:999px",
      "pointer-events:none",
      "box-shadow:0 6px 24px rgba(0,0,0,.4)"
    ].join(";");
    document.documentElement.appendChild(banner);
  }
})();
"""


def load_settings() -> dict[str, str]:
    settings = dict(DEFAULT_SETTINGS)
    if not Path(settings["folder"]).is_dir():
        settings["folder"] = str(Path.home())

    try:
        stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(stored, dict):
        return settings

    if stored.get("format") in OUTPUT_FORMATS:
        settings["format"] = stored["format"]
    if stored.get("quality") in QUALITY_OPTIONS:
        settings["quality"] = stored["quality"]

    folder = stored.get("folder")
    if isinstance(folder, str) and folder.strip() and Path(folder).is_dir():
        settings["folder"] = folder
    return settings


def save_settings(settings: dict[str, str]) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass


class Api:
    """Methods exposed to the control-panel page through pywebview."""

    def __init__(self, app: "App") -> None:
        self._app = app

    def get_state(self) -> dict[str, Any]:
        return {
            "settings": dict(self._app.settings),
            "engines": {
                "ytdlp": yt_dlp.version.__version__,
                "ffmpeg": shutil.which("ffmpeg") is not None,
            },
        }

    def search(self, text: str) -> dict[str, Any]:
        query = (text or "").strip()
        if not query:
            return {"ok": False, "error": "Type a search or paste a YouTube link first."}
        if self._app.is_busy():
            return {"ok": False, "error": "A download is already running."}

        video_url = normalize_video_url(query)
        if video_url:
            if not self._app.start_download(video_url):
                return {"ok": False, "error": "A download is already running."}
            return {"ok": True, "mode": "video"}

        page = youtube_page_url(query) or search_url(query)
        if not self._app.open_browser(page):
            return {"ok": False, "error": "Could not open the YouTube window."}
        return {"ok": True, "mode": "browser"}

    def video_clicked(self, url: str) -> bool:
        video_url = normalize_video_url(url or "")
        if not video_url:
            return False
        return self._app.start_download(video_url)

    def set_setting(self, key: str, value: str) -> bool:
        if key == "format" and value in OUTPUT_FORMATS:
            self._app.settings["format"] = value
        elif key == "quality" and value in QUALITY_OPTIONS:
            self._app.settings["quality"] = value
        else:
            return False
        save_settings(self._app.settings)
        return True

    def choose_folder(self) -> str | None:
        if self._app.is_busy():
            return None
        try:
            result = self._app.window.create_file_dialog(
                webview.FileDialog.FOLDER,
                directory=self._app.settings.get("folder") or "",
            )
        except Exception:
            return None
        if not result:
            return None
        folder = str(result[0])
        if not Path(folder).is_dir():
            return None
        self._app.settings["folder"] = folder
        save_settings(self._app.settings)
        return folder

    def cancel(self) -> bool:
        return self._app.cancel_download()

    def open_folder(self) -> bool:
        return self._app.open_folder()


class BrowserApi:
    """Only the click callback is exposed to the embedded YouTube page."""

    def __init__(self, api: Api) -> None:
        self._api = api

    def video_clicked(self, url: str) -> bool:
        return self._api.video_clicked(url)


class App:
    def __init__(self) -> None:
        self.settings = load_settings()
        self.job: DownloadJob | None = None
        self._lock = threading.Lock()
        self._browser_lock = threading.Lock()
        self._shutdown = False

        self.api = Api(self)
        self.browser_api = BrowserApi(self.api)
        self.window = webview.create_window(
            MAIN_TITLE,
            str(UI_INDEX),
            js_api=self.api,
            width=620,
            height=800,
            min_size=(520, 660),
            background_color="#0b0c10",
        )
        self.window.events.closing += self._on_main_closing

        self.browser_window: webview.Window | None = None

    # -- downloads ---------------------------------------------------------

    def is_busy(self) -> bool:
        with self._lock:
            return self._job_busy_locked()

    def _job_busy_locked(self) -> bool:
        return self.job is not None and self.job.is_running

    def start_download(self, video_url: str) -> bool:
        with self._lock:
            if self._job_busy_locked():
                return False
            settings = dict(self.settings)
            job = DownloadJob(
                url=video_url,
                out_format=settings.get("format", "mp4"),
                quality=settings.get("quality", "best"),
                folder=settings.get("folder") or str(Path.home()),
                emit=self._emit,
            )
            self.job = job
            threading.Thread(
                target=job.run, name="download", daemon=True
            ).start()

        self._close_browser()
        return True

    def cancel_download(self) -> bool:
        with self._lock:
            job = self.job
        if job is not None and job.is_running:
            job.cancel()
            return True
        return False

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        window = self.window
        if window is None:
            return
        payload = json.dumps({"type": event_type, "data": data})
        try:
            window.evaluate_js(f"window.handleEvent({payload})")
        except Exception:
            pass

    # -- YouTube window ----------------------------------------------------

    def open_browser(self, url: str) -> bool:
        with self._browser_lock:
            window = self.browser_window
            if window is None:
                try:
                    window = self._create_browser_window()
                except Exception:
                    window = None
                if window is None:
                    return False
                self.browser_window = window

            try:
                window.load_url(url)
            except Exception:
                return False
        return True

    def _create_browser_window(self) -> webview.Window | None:
        window = webview.create_window(
            BROWSER_TITLE,
            html=LOADING_HTML,
            js_api=self.browser_api,
            width=1180,
            height=820,
            min_size=(760, 560),
            background_color="#0f0f0f",
        )
        if window is None:
            return None
        window.events.loaded += self._on_browser_loaded
        window.events.closed += lambda: self._forget_browser(window)
        return window

    def _on_browser_loaded(self) -> None:
        if self._shutdown:
            return
        window = self.browser_window
        if window is None:
            return

        # Capture clicks on video links so the download starts without
        # leaving the results page.
        try:
            window.evaluate_js(HOOK_JS)
        except Exception:
            pass  # Navigation fallback below still catches the video.

        try:
            current_url = window.get_current_url() or ""
        except Exception:
            return

        video_url = normalize_video_url(current_url)
        if video_url:
            self.start_download(video_url)

    def _forget_browser(self, window: webview.Window) -> None:
        if self.browser_window is window:
            self.browser_window = None

    def _close_browser(self) -> None:
        with self._browser_lock:
            window = self.browser_window
            self.browser_window = None
        if window is not None:
            threading.Thread(
                target=self._destroy_window, args=(window,), daemon=True
            ).start()

    @staticmethod
    def _destroy_window(window: webview.Window) -> None:
        try:
            window.destroy()
        except Exception:
            pass

    # -- misc --------------------------------------------------------------

    def open_folder(self) -> bool:
        folder = Path(self.settings.get("folder") or "")
        if not folder.is_dir():
            return False
        try:
            if sys.platform == "win32" and hasattr(os, "startfile"):
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except OSError:
            return False
        return True

    def _on_main_closing(self) -> None:
        self._shutdown = True
        with self._lock:
            job = self.job
        if job is not None and job.is_running:
            job.cancel()
        self._close_browser()
        return None


def main() -> None:
    App()
    webview.start(
        debug=False,
        private_mode=False,
        storage_path=str(STORAGE_DIR),
    )


if __name__ == "__main__":
    main()
