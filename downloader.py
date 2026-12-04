"""Download engine for lil yt downloader.

Wraps yt-dlp + ffmpeg: metadata lookup, quality selection with a graceful
fallback to the best available stream, MP4 merging and MP3 extraction.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote_plus, urlparse

import yt_dlp
from yt_dlp.utils import DownloadCancelled, DownloadError

Emitter = Callable[[str, dict[str, Any]], None]

VIDEO_ID_RE = re.compile(r"^[\w-]{11}$")
YOUTUBE_HOSTS = {"youtube.com", "music.youtube.com"}
OUTPUT_FORMATS = ("mp4", "mp3")
QUALITY_OPTIONS = ("best", "2160", "1440", "1080", "720", "480", "360")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_ERROR_LIMIT = 400


def _clean_host(netloc: str) -> str:
    host = netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    elif host.startswith("m."):
        host = host[2:]
    return host


def normalize_video_url(text: str) -> str | None:
    """Return a canonical watch URL when *text* points at a YouTube video."""
    raw = (text or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None

    host = _clean_host(parsed.netloc)
    parts = [part for part in parsed.path.split("/") if part]

    if host == "youtu.be":
        if parts and VIDEO_ID_RE.match(parts[0]):
            return f"https://www.youtube.com/watch?v={parts[0]}"
        return None

    if host not in YOUTUBE_HOSTS:
        return None

    if parsed.path == "/watch":
        video_id = (parse_qs(parsed.query).get("v") or [""])[0]
        if VIDEO_ID_RE.match(video_id):
            return f"https://www.youtube.com/watch?v={video_id}"
        return None

    if len(parts) >= 2 and parts[0] in {"shorts", "live", "embed"}:
        if VIDEO_ID_RE.match(parts[1]):
            return f"https://www.youtube.com/watch?v={parts[1]}"

    return None


def youtube_page_url(text: str) -> str | None:
    """Return *text* unchanged when it is any YouTube URL (search, home, …)."""
    raw = (text or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        if not re.match(r"(?i)^(?:www\.|m\.)?(?:youtube\.com|youtu\.be)(?:/|$)", raw):
            return None
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    host = _clean_host(parsed.netloc)
    if host in YOUTUBE_HOSTS or host == "youtu.be":
        return raw
    return None


def search_url(query: str) -> str:
    return "https://www.youtube.com/results?search_query=" + quote_plus(query)


def _pick_target_height(heights: list[int], quality: str) -> int | None:
    """Highest available height at or below the request; best available otherwise."""
    if not heights:
        return None
    if quality == "best":
        return heights[0]
    try:
        wanted = int(quality)
    except (TypeError, ValueError):
        return heights[0]
    for height in heights:
        if height <= wanted:
            return height
    return heights[0]


def build_format_selector(out_format: str, quality: str) -> str:
    """yt-dlp format string. The trailing `/b` guarantees a best-quality fallback."""
    if out_format == "mp3":
        return "ba/b"
    if quality == "best" or quality not in QUALITY_OPTIONS:
        return "bv*+ba[ext=m4a]/bv*+ba/b"
    limit = int(quality)
    return (
        f"bv*[height<={limit}]+ba[ext=m4a]/"
        f"bv*[height<={limit}]+ba/"
        f"b[height<={limit}]/b"
    )


def friendly_error(exc: Exception) -> str:
    message = _ANSI_RE.sub("", str(exc)).strip()
    message = re.sub(r"^ERROR:\s*", "", message)
    lowered = message.lower()
    if "sign in to confirm" in lowered or "not a bot" in lowered:
        return (
            "YouTube requested a sign-in / bot check for this video. "
            "Only public videos are supported — try another video or update yt-dlp."
        )
    if "confirm your age" in lowered or "age-restricted" in lowered:
        return "This video is age-restricted. Sign-in is not supported, so it can't be downloaded."
    if "unsupported url" in lowered:
        return "That link is not a supported YouTube video."
    if "ffmpeg" in lowered and "not found" in lowered:
        return "ffmpeg was not found on PATH. Install ffmpeg, then try again."
    if not message:
        return "Something went wrong while downloading."
    return message[:_ERROR_LIMIT]


def _thumbnail(info: dict[str, Any]) -> str | None:
    thumb = info.get("thumbnail")
    if thumb:
        return thumb
    thumbs = info.get("thumbnails") or []
    if thumbs and isinstance(thumbs[-1], dict):
        return thumbs[-1].get("url")
    return None


class DownloadJob:
    """One download, driven by yt-dlp, reporting progress through *emit*."""

    def __init__(
        self,
        url: str,
        out_format: str,
        quality: str,
        folder: str,
        emit: Emitter,
    ) -> None:
        self.url = url
        self.out_format = out_format if out_format in OUTPUT_FORMATS else "mp4"
        self.quality = quality if quality in QUALITY_OPTIONS else "best"
        self.folder = Path(folder).expanduser()
        self._emit = emit
        self._cancel = threading.Event()
        self._last_emit = 0.0
        self.is_running = True

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._emit("status", {"text": "Fetching video info…"})

            ydl = yt_dlp.YoutubeDL(self._options())
            info = self._extract(ydl)
            heights = sorted(
                {int(f["height"]) for f in info.get("formats") or [] if f.get("height")},
                reverse=True,
            )
            target = (
                _pick_target_height(heights, self.quality)
                if self.out_format == "mp4"
                else None
            )
            self._emit(
                "metadata",
                {
                    "title": info.get("title") or "Untitled video",
                    "uploader": info.get("uploader") or info.get("channel") or "",
                    "duration": info.get("duration"),
                    "thumbnail": _thumbnail(info),
                    "heights": heights,
                    "target_height": target,
                    "requested_quality": self.quality,
                    "format": self.out_format,
                    "url": self.url,
                },
            )

            if self.cancelled:
                self._emit("cancelled", {})
                return

            self._emit("status", {"text": self._download_text(target)})
            result = ydl.download([self.url])
            if self.cancelled:
                self._emit("cancelled", {})
                return
            if result:
                raise DownloadError("The download did not complete.")

            self._emit(
                "done",
                {
                    "folder": str(self.folder),
                    "format": self.out_format,
                    "target_height": target,
                },
            )
        except DownloadCancelled:
            self._emit("cancelled", {})
        except DownloadError as exc:
            if self.cancelled:
                self._emit("cancelled", {})
            else:
                self._emit("error", {"message": friendly_error(exc)})
        except Exception as exc:  # noqa: BLE001 - every failure belongs in the UI
            if self.cancelled:
                self._emit("cancelled", {})
            else:
                self._emit("error", {"message": friendly_error(exc)})
        finally:
            self.is_running = False

    def _options(self) -> dict[str, Any]:
        options: dict[str, Any] = {
            "format": build_format_selector(self.out_format, self.quality),
            "outtmpl": str(self.folder / "%(title)s [%(id)s].%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "windowsfilenames": True,
            "retries": 3,
            "fragment_retries": 3,
            "concurrent_fragment_downloads": 4,
            "progress_hooks": [self._on_progress],
            "postprocessor_hooks": [self._on_postprocessor],
        }
        if self.out_format == "mp3":
            options["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "0",
                }
            ]
        else:
            options["merge_output_format"] = "mp4"
        return options

    def _extract(self, ydl: yt_dlp.YoutubeDL) -> dict[str, Any]:
        info = ydl.extract_info(self.url, download=False)
        if not info:
            raise DownloadError("No video information was returned.")
        if info.get("_type") == "playlist":
            entries = [entry for entry in info.get("entries") or [] if entry]
            if not entries:
                raise DownloadError("No downloadable video was found at this URL.")
            info = entries[0]
        return info

    def _on_progress(self, data: dict[str, Any]) -> None:
        if self.cancelled:
            raise DownloadCancelled("Cancelled by the user")

        if data.get("status") != "downloading":
            return

        now = time.monotonic()
        if now - self._last_emit < 0.15:
            return
        self._last_emit = now

        total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
        downloaded = data.get("downloaded_bytes") or 0
        self._emit(
            "progress",
            {
                "percent": round(downloaded * 100.0 / total, 1) if total else None,
                "downloaded": downloaded,
                "total": total or None,
                "speed": data.get("speed"),
                "eta": data.get("eta"),
            },
        )

    def _on_postprocessor(self, data: dict[str, Any]) -> None:
        if data.get("status") != "started":
            return
        name = data.get("postprocessor") or ""
        if "ExtractAudio" in name:
            text = "Converting to MP3…"
        elif "Merger" in name:
            text = "Merging video + audio…"
        elif "MoveFiles" in name:
            text = "Saving file…"
        else:
            return
        self._emit("status", {"text": text})

    def _download_text(self, target: int | None) -> str:
        if self.out_format == "mp3":
            return "Downloading audio → MP3…"
        return f"Downloading {target}p…" if target else "Downloading…"
