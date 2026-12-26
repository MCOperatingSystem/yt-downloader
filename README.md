# YT Downloader

Download YouTube videos in full quality, up to 8K.

1. Paste a link.
2. Pick one of the qualities the video really has, or sound only (MP3 or M4A).
3. Press Download. Videos are saved as `.mp4` in your Videos folder unless you pick another.

Playlists and channels work too, and so do most other video sites.

If a video is age-restricted, or YouTube asks whether you're a robot, turn on **☰ → Use my
browser's YouTube sign-in** (MC-Browser, Firefox and other Firefox-based browsers).

## How it works

The downloading is done by [yt-dlp](https://github.com/yt-dlp/yt-dlp), with
[Deno](https://deno.com) to run YouTube's own JavaScript (without that, YouTube only gives low
quality) and ffmpeg to join picture and sound. YouTube changes often, so the app gets yt-dlp
and Deno from PyPI on first start, checks them, and keeps them up to date by itself in
`~/.local/share/yt-downloader/engine`.

Only download videos you're allowed to.

## Install

**Windows:** run `yt-downloader-VERSION-windows-setup.exe` from [Releases](../../releases)
(ffmpeg comes with it).
On a PC with an ARM processor (Snapdragon), take `yt-downloader-VERSION-windows-arm64-setup.exe`.

**Mac (not tested):** `yt-downloader-VERSION-mac-apple-silicon-untested.dmg`, or `mac-intel` for an Intel Mac, from
[Releases](../../releases). Nobody has tried it on a real Mac, so parts of it may not work. macOS 14 or newer; the first
time, allow it in System Settings > Privacy & Security.

**Linux:** Get the `.rpm`, `.deb` or Arch package from [Releases](../../releases), or from the MCOS Store.

## Building

Every merge to `main` tests the app, builds all three packages, installs each on its system
and publishes them as a new release (`.github/workflows/build.yml`). `mcos-build.json` lets
the MCOS Store build it from source. Tests: `python3 -m unittest discover -s tests`.

## On a phone

The Android app is in `phone/`: install it with MCOS Updater, or take `yt-downloader-VERSION.apk`
from the releases. In the YouTube app, press Share and pick YT Downloader. It uses the same
`engine.py`; yt-dlp runs inside the app and updates itself, QuickJS stands in for Deno, and FFmpeg
comes with it (built by
[the MCOS phone kit](https://github.com/Kinggregv2/MCOS-store/tree/main/phone-kit)).
