# yt-download-local

A small, fully local GUI around yt-dlp and ffmpeg. Search YouTube inside the
app, click a video, and it downloads to your folder as MP4 or MP3.

## What it does

- Type a search term (or paste a YouTube video link) and press **Search**.
- Searches open the real YouTube results page in the app's own window.
- Click any video result — the app grabs the link and downloads it.
- Pick **MP4** (video) or **MP3** (audio), a target quality, and a save folder.
- If the video doesn't have the requested quality, the best available one is
  downloaded instead (e.g. asking for 1080p on a 360p video gets you 360p).
- Everything runs locally. The only network traffic is YouTube itself, and
  settings are saved in `config.json` next to the app.

## Requirements

- Windows 10/11 with the WebView2 runtime (preinstalled with Edge).
- Python 3.
- ffmpeg on `PATH` (already installed on this machine).
- The Python packages listed in `requirements.txt` (pywebview and yt-dlp).

## Setup

```bat
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Run

Double-click `run.bat`, or start it from a terminal (useful for seeing errors):

```bat
.venv\Scripts\python main.py
```

## Notes

- Google blocks sign-in inside embedded browsers, so this app supports public
  videos only. Age-restricted and members-only videos will fail with an error.
- yt-dlp occasionally needs updating when YouTube changes things:
  `.venv\Scripts\python -m pip install -U yt-dlp`
- Downloads are named `<video title> [<video id>].<ext>` by yt-dlp.

## Notice
- The project was developed with AI assistance using DeepSeek 4.1 Flash in FreeBuff
