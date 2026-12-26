# SPDX-License-Identifier: GPL-3.0-or-later
"""A small video site on this computer: a video in 4K, 1080p and 360p with separate sound, like
YouTube's, so the real download path can be tested without YouTube."""
import functools
import http.server
import os
import subprocess
import threading


def serve(folder):
    """Makes the video in folder and serves it. Returns the site's address."""
    known = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    video = (["libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-row-mt", "1"] if "libvpx-vp9" in known
             else ["libx264", "-preset", "ultrafast"])      # (the FFmpeg for Windows on ARM can't make VP9)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2",
         "-f", "lavfi", "-i", "sine=d=2", "-map", "0:v", "-map", "0:v", "-map", "0:v", "-map", "1:a",
         "-c:v", *video,
         "-s:v:0", "3840x2160", "-b:v:0", "6M", "-s:v:1", "1920x1080", "-b:v:1", "2M",
         "-s:v:2", "640x360", "-b:v:2", "300k", "-c:a", "aac",
         "-f", "dash", "-dash_segment_type", "mp4", folder.replace(os.sep, "/") + "/video.mpd"], check=True)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
    return f"http://127.0.0.1:{server.server_port}"


def streams(path):
    """{"video": height, "audio": codec} of a file."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,height",
                          "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout
    found = {}
    for line in out.split():
        codec, kind, *height = line.split(",")
        found[kind] = int(height[0]) if kind == "video" else codec
    return found
