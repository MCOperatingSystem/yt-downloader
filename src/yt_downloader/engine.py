# SPDX-License-Identifier: GPL-3.0-or-later
"""The part that talks to YouTube: yt-dlp, kept up to date by the app itself.

YouTube changes every few weeks and an old yt-dlp then fails or only gets 360p, so the copy in
a Linux distribution is no use. The app downloads yt-dlp, its yt-dlp-ejs scripts and the Deno
JavaScript runtime (without one YouTube holds back most qualities) from PyPI, checks their
SHA-256 and keeps them in ~/.local/share/yt-downloader/engine."""
import configparser
import contextlib
import glob
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

if sys.platform == "win32":
    import ctypes
    import msvcrt
else:
    import fcntl

APP = "yt-downloader"
PYPI = os.environ.get("YT_DOWNLOADER_PYPI", "https://pypi.org/pypi")
CHECK_EVERY = 12 * 3600
DENO = "deno.exe" if sys.platform == "win32" else "deno"


class EngineError(Exception):
    """Something went wrong; the text is one plain sentence for the person."""

    def __init__(self, text, details="", retry_with_update=False):
        super().__init__(text)
        self.details = details
        self.retry_with_update = retry_with_update


class Stopped(Exception):
    pass


def data_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), APP)


def version_key(v):
    return [int(n) for n in re.findall(r"\d+", v)]


@contextlib.contextmanager
def only_one(path):
    """Waits until no other open window has this file."""
    with open(path, "w") as f:
        if sys.platform != "win32":
            fcntl.flock(f, fcntl.LOCK_EX)
            yield
            return
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.2)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def alive(pid):
    """True while the program with this number runs."""
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except PermissionError:
            pass
        except OSError:
            return False
        return True
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.OpenProcess(0x100000, False, pid))  # SYNCHRONIZE
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(handle, 0) == 0x102           # WAIT_TIMEOUT: not ended yet
    finally:
        kernel.CloseHandle(handle)


# ---- installing and updating -------------------------------------------------------------

def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": APP}), timeout=30)


def _pypi(name, version=None):
    with _open(f"{PYPI}/{name}/{version + '/' if version else ''}json") as r:
        return json.load(r)


def _wheel(info, want):
    for f in info["urls"]:
        if f["packagetype"] == "bdist_wheel" and want(f["filename"]):
            return f
    raise EngineError(f"This computer's processor ({platform.machine()}) isn't supported.")


def _fetch(f, path, report):
    """Downloads one PyPI file and checks it."""
    digest, done = hashlib.sha256(), 0
    with _open(f["url"]) as r, open(path, "wb") as out:
        while chunk := r.read(1 << 18):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            report(done, f["size"])
    if digest.hexdigest() != f["digests"]["sha256"]:
        raise EngineError("The download was damaged on the way. Try again.")


class Engine:
    def __init__(self, root=None):
        self.root = root or os.path.join(data_dir(), "engine")
        self.lock = threading.Lock()

    # The current engine is the newest complete folder: yt-dlp-VERSION, deno-VERSION.
    def _installed(self, name):
        found = []
        for d in glob.glob(os.path.join(glob.escape(self.root), name + "-[0-9]*")):
            if os.path.exists(os.path.join(d, "complete")):
                found.append(d)
        return sorted(found, key=lambda d: version_key(os.path.basename(d)))

    @property
    def ytdlp(self):
        got = self._installed("yt-dlp")
        return got[-1] if got else None

    @property
    def deno(self):
        got = self._installed("deno")
        return os.path.join(got[-1], DENO) if got else None

    @property
    def version(self):
        return os.path.basename(self.ytdlp)[len("yt-dlp-"):] if self.ytdlp else None

    def ready(self):
        return bool(self.ytdlp and self.deno)

    def update_due(self):
        try:
            return abs(time.time() - os.path.getmtime(os.path.join(self.root, "checked"))) > CHECK_EVERY
        except OSError:
            return True

    def update(self, report=lambda done, total: None):
        """Installs the newest engine. True if anything changed."""
        with self.lock:
            try:
                os.makedirs(self.root, exist_ok=True)
                with only_one(os.path.join(self.root, "lock")):
                    changed = self._update(report)
                    with open(os.path.join(self.root, "checked"), "w"):
                        pass
                    return changed
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                raise EngineError("Couldn't reach the internet. Check your connection and try again.", str(e))
            except OSError as e:
                raise EngineError(disk_message(e), str(e))
            except (ValueError, KeyError, zipfile.BadZipFile) as e:
                raise EngineError("Couldn't get the YouTube part of the app. Try again in a bit.", repr(e))

    def _update(self, report):
        info = _pypi("yt-dlp")
        version = info["info"]["version"]
        needs = info["info"].get("requires_dist") or []
        minimum = re.search(r">=\s*([\d.]+)", info["info"].get("requires_python") or "")
        if minimum and sys.version_info[:2] < tuple(version_key(minimum[1])[:2]):
            if self.ready():
                return False
            raise EngineError(f"This needs Python {minimum[1]} or newer. Update your system first.")
        changed = False
        deno_min = next((m[1] for n in needs if (m := re.match(r"deno>=([\d.]+)", n))), "2")
        have = self._installed("deno")
        if not have or version_key(os.path.basename(have[-1])) < version_key(deno_min):
            machine = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine().lower(), platform.machine())
            deno = _pypi("deno")
            if sys.platform == "win32":
                wheel = _wheel(deno, lambda n: n.endswith("win_amd64.whl"))
            elif sys.platform == "darwin":
                chip = "arm64" if machine == "aarch64" else machine
                wheel = _wheel(deno, lambda n: "macosx" in n and n.endswith(chip + ".whl"))
            else:
                wheel = _wheel(deno, lambda n: "manylinux" in n and n.endswith(machine + ".whl"))
            self._install("deno", deno["info"]["version"], [wheel], report)
            changed = True
        if self.version != version:
            ejs = next(m[1] for n in needs if (m := re.match(r"yt-dlp-ejs==([\d.]+)", n)))
            pure = lambda n: n.endswith("-none-any.whl")  # noqa: E731
            self._install("yt-dlp", version,
                          [_wheel(info, pure), _wheel(_pypi("yt-dlp-ejs", ejs), pure)], report)
            changed = True
        # one older copy stays: a download that's running may still be using it
        for name in ("yt-dlp", "deno"):
            for old in self._installed(name)[:-2]:
                shutil.rmtree(old, ignore_errors=True)
        return changed

    def _install(self, name, version, wheels, report):
        final = os.path.join(self.root, f"{name}-{version}")
        tmp = os.path.join(self.root, "new")
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(final, ignore_errors=True)
        os.makedirs(tmp)
        for f in wheels:
            path = os.path.join(tmp, "download.whl")
            _fetch(f, path, report)
            with zipfile.ZipFile(path) as z:
                if name == "deno":
                    member = next(n for n in z.namelist() if n.endswith(".data/scripts/" + DENO))
                    with z.open(member) as src, open(os.path.join(tmp, DENO), "wb") as out:
                        shutil.copyfileobj(src, out)
                    os.chmod(os.path.join(tmp, DENO), 0o755)
                else:
                    z.extractall(tmp)
            os.remove(path)
        with open(os.path.join(tmp, "complete"), "w"):
            pass
        os.rename(tmp, final)

    # ---- running yt-dlp ----

    def command(self, args, profile=None):
        if not self.ready():
            raise EngineError("The YouTube part of the app isn't downloaded yet. Try again in a moment.")
        cmd = [sys.executable or "/usr/bin/python3", "-m", "yt_dlp", "--ignore-config", "--no-colors",
               "--js-runtimes", "deno:" + self.deno, "--cache-dir", os.path.join(data_dir(), "cache"),
               "--socket-timeout", "20"]
        if profile:
            cmd += ["--cookies-from-browser", "firefox:" + profile]
        return cmd + args

    def popen(self, args, profile=None):
        folder = self.ytdlp
        env = dict(os.environ, PYTHONPATH=folder or "", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        return subprocess.Popen(self.command(args, profile), cwd=folder, env=env, text=True,
                                encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)


def kill(process):
    """Stops yt-dlp and the ffmpeg it started."""
    if process and process.poll() is None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


# ---- plain error messages ----------------------------------------------------------------

def disk_message(e):
    if getattr(e, "errno", None) == 28:
        return "The drive is full. Free up some space and try again."
    if getattr(e, "errno", None) in (13, 30):
        return "Can't save in that folder. Pick another one."
    return "Couldn't save the file. Pick another folder and try again."


ERRORS = [  # (text in yt-dlp's error, what to tell the person, a newer yt-dlp could help)
    (r"No space left", "The drive is full. Free up some space and try again.", False),
    (r"Permission denied|Read-only file system", "Can't save in that folder. Pick another one.", False),
    (r"confirm your age|age.restricted|inappropriate for some users",
     "This video is age-restricted. In the ☰ menu, turn on “Use my browser's YouTube sign-in”.", False),
    (r"not a bot", "YouTube wants to check you're not a robot. In the ☰ menu, turn on “Use my browser's "
                   "YouTube sign-in”, or try again later.", False),
    (r"Private video|video is private", "This video is private.", False),
    (r"members.only|available to this channel's members|Join this channel", "This video is only for the channel's paying members.", False),
    (r"not (made this video )?available in your country|geo.?restrict", "This video is blocked in your country.", False),
    (r"Premieres in|will begin in|live event will", "This video hasn't started yet. Try again once it's out.", False),
    (r"Video unavailable|has been removed|account .*terminated|no longer available|does not exist",
     "This video doesn't exist or was removed.", False),
    (r"DRM", "This video is copy-protected, so it can't be downloaded.", False),
    (r"ffmpeg.*(not found|not installed)|ffprobe.*not found", "ffmpeg is missing. Install it, then try again.", False),
    (r"Too Many Requests|HTTP Error 429", "YouTube says you've downloaded too much for now. Try again in an hour.", False),
    (r"name resolution|Name or service not known|Network is unreachable|No route to host|Connection refused"
     r"|timed out|Failed to resolve", "Couldn't reach the site. Check your internet connection and try again.", False),
    (r"HTTP Error 404|HTTP Error 410|Unsupported URL|is not a valid URL|Incomplete YouTube ID", "There's no video at that link. Copy it again from the video's page.", False),
]


def explain(stderr):
    errors = [line for line in stderr.splitlines() if line.startswith("ERROR")]
    text = "\n".join(errors) or stderr
    for pattern, message, retry in ERRORS:
        if re.search(pattern, text, re.I):
            return EngineError(message, stderr, retry)
    return EngineError("That didn't work. YouTube may have changed something; try again later today.",
                       stderr, True)


# ---- links -------------------------------------------------------------------------------

def clean_link(text):
    """The link in what was pasted, or None."""
    text = text.strip()
    m = re.search(r"https?://\S+", text, re.I)
    if m:
        return m[0].rstrip("<>\"'")
    if re.match(r"^([\w-]+\.)+[a-z]{2,}/\S+$", text, re.I):
        return "https://" + text
    return None


def playlist_in(link):
    """The playlist's own link when a video was opened from a playlist, else None."""
    url = urllib.parse.urlsplit(link)
    host = (url.hostname or "").lower()
    if not (host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")):
        return None
    q = urllib.parse.parse_qs(url.query)
    listing = q.get("list", [""])[0]
    # RD… lists are endless mixes YouTube makes up; WL and LL are private to the account
    if not listing or listing.startswith("RD") or (host != "youtu.be" and "v" not in q):
        return None
    return "https://www.youtube.com/playlist?list=" + urllib.parse.quote(listing)


# ---- looking a link up -------------------------------------------------------------------

NAMES = {4320: "8K", 2160: "4K", 1440: "2K", 1080: "Full HD", 720: "HD"}
STEPS = (4320, 2160, 1440, 1080, 720, 480, 360)


def _size(f):
    return f.get("filesize") or f.get("filesize_approx") or 0


def qualities(info):
    """[{res, label, size}] a video really has, best first. res is the picture's shorter side."""
    formats = info.get("formats") or []
    sound = max((_size(f) for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"
                 and f.get("ext") == "m4a"), default=0)
    best = {}
    for f in formats:
        if f.get("vcodec") in (None, "none") or not f.get("height"):
            continue
        res = min(f["height"], f.get("width") or f["height"])
        codec = f["vcodec"]
        # the same order as SORT below, so the size shown is the size you get
        rank = (round(f.get("fps") or 0), (f.get("dynamic_range") or "SDR") == "SDR",
                2 if codec.startswith(("vp9", "vp09")) else 1 if codec.startswith("avc") else 0,
                f.get("tbr") or 0)
        if res not in best or rank > best[res][0]:
            best[res] = (rank, f)
    out = []
    for res in sorted(best, reverse=True):
        (fps, *_), f = best[res]
        note = re.match(r"(\d{3,4})p", f.get("format_note") or "")
        name = int(note[1]) if note else res  # wide films: 3840x1600 is still called 2160p
        size = _size(f)
        out.append({
            "res": res, "name": name,
            "label": f"{name}p{fps if fps > 30 else ''}" + (f" ({NAMES[name]})" if name in NAMES else ""),
            "size": size + (sound if f.get("acodec") in (None, "none") else 0) if size else 0,
        })
    return out


def _videos(info):
    """Every video in a playlist or channel (a channel has Videos/Shorts lists inside)."""
    for e in info.get("entries") or []:
        if not e:
            continue
        if e.get("entries") is not None:
            yield from _videos(e)
        elif e.get("url") or e.get("webpage_url"):
            title = e.get("title") or e.get("id") or "Video"
            if title not in ("[Private video]", "[Deleted video]"):
                yield {"url": e.get("url") or e["webpage_url"], "title": title}


def thumbnail(info):
    jpgs = [t for t in info.get("thumbnails") or [] if re.search(r"\.(jpg|jpeg|png)(\?|$)", t.get("url") or "")]
    small = [t for t in jpgs if 200 <= (t.get("width") or 0) <= 700]
    pick = (small or jpgs)[-1:] or [{}]
    return pick[0].get("url")


class Lookup:
    """Finds out what's at a link. run() returns {kind: video|playlist, …}."""

    def __init__(self, engine, link, profile=None):
        self.engine, self.link, self.profile = engine, link, profile
        self.process, self.stopped = None, False

    def stop(self):
        self.stopped = True
        kill(self.process)

    def run(self):
        info, warnings = self._ask()
        if "entries" in info:
            videos = list(_videos(info))
            if not videos:
                raise EngineError("There are no videos in that playlist, or it's private.")
            return {"kind": "playlist", "title": info.get("title") or "Playlist", "videos": videos,
                    "url": self.link}
        if info.get("is_live") or info.get("live_status") == "is_live":
            raise EngineError("This is live right now. Download it once the stream is over.")
        if info.get("live_status") == "is_upcoming":
            raise EngineError("This video hasn't started yet. Try again once it's out.")
        found = qualities(info)
        return {
            "kind": "video", "title": info.get("title") or "Video", "url": self.link,
            "channel": info.get("channel") or info.get("uploader") or "",
            "duration": info.get("duration") or 0, "thumbnail": thumbnail(info),
            "qualities": found, "playlist": playlist_in(self.link),
            # YouTube held the better qualities back, instead of the video just being old
            "held_back": bool(found and found[0]["res"] <= 360 and re.search(
                r"challenge|JavaScript runtime|formats? (may|have been|will be)", warnings, re.I)),
        }

    def _ask(self):
        self.process = self.engine.popen(["-J", "--flat-playlist", "--no-playlist", "--", self.link], self.profile)
        if self.stopped:
            kill(self.process)
        out, err = self.process.communicate()
        if self.stopped:
            raise Stopped
        try:
            info = json.loads(out)
        except ValueError:
            info = None
        if self.process.returncode or not isinstance(info, dict):
            raise explain(err)
        return info, err


# ---- downloading -------------------------------------------------------------------------

# Resolution first, then frame rate; normal colours over HDR (HDR looks grey on normal screens);
# VP9 over AV1 at the same size (more computers play it smoothly); AAC sound fits every .mp4 player.
SORT = "res{limit},fps,+hdr,vcodec:vp9,aext:m4a"


def choice_args(choice):
    """choice: "best", a resolution (int), "mp3" or "m4a"."""
    if choice == "mp3":
        return ["-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    if choice == "m4a":
        return ["-f", "ba[ext=m4a]/ba/b", "-x", "--audio-format", "m4a"]
    limit = "" if choice == "best" else f":{int(choice)}"
    return ["-f", "bv*+ba/b", "-S", SORT.format(limit=limit),
            "--merge-output-format", "mp4", "--remux-video", "mp4"]


def safe_name(title):
    name = re.sub(r'[\x00-\x1f\x7f]', "", title)
    name = re.sub(r'[/\\:*?"<>|]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    while len(name.encode()) > 180:
        name = name[:-1]
    return name.strip(" .") or "Video"


_names_lock = threading.Lock()
_names_used = set()


def free_name(folder, title, ext):
    """A file name nothing in the folder has yet, reserved for this run of the app."""
    base, n = safe_name(title), 1
    with _names_lock:
        while True:
            path = os.path.join(folder, base + (f" ({n})" if n > 1 else "") + "." + ext)
            if path not in _names_used and not os.path.lexists(path):
                _names_used.add(path)
                return path
            n += 1


class Download:
    """One video. report(percent or None, bytes per second or 0, seconds left or None)."""
    _count = 0

    def __init__(self, engine, url, title, folder, choice, report=lambda *a: None, profile=None):
        self.engine, self.url, self.title, self.folder = engine, url, title, folder
        self.choice, self.report, self.profile = choice, report, profile
        self.process, self.stopped, self.path = None, False, None
        with _names_lock:
            Download._count += 1
            number = Download._count
        # Half-finished files live in here (same drive, so the finished file just moves).
        self.temp = os.path.join(folder, f".{APP}-{os.getpid()}-{number}")

    def stop(self):
        self.stopped = True
        kill(self.process)

    def clean(self):
        shutil.rmtree(self.temp, ignore_errors=True)
        for _ in range(20 if sys.platform == "win32" else 0):
            # Windows keeps a stopped ffmpeg's files locked for a moment.
            if not os.path.exists(self.temp):
                break
            time.sleep(0.1)
            shutil.rmtree(self.temp, ignore_errors=True)

    def run(self):
        """Downloads and returns the file's path. Running it again after an error carries on."""
        try:
            os.makedirs(self.temp, exist_ok=True)
        except OSError as e:
            raise EngineError(disk_message(e), str(e))
        try:
            made = self._download()
            ext = os.path.splitext(made)[1].lstrip(".")
            self.path = free_name(self.folder, self.title, ext)
            os.rename(made, self.path)
        except OSError as e:
            raise EngineError(disk_message(e), str(e))
        self.clean()
        return self.path

    def _download(self):
        args = choice_args(self.choice) + [
            "--no-playlist", "--embed-metadata", "--no-mtime", "-N", "4", "--retries", "10",
            "--fragment-retries", "10", "--abort-on-unavailable-fragments",
            "--newline", "--progress", "--progress-delta", "0.3", "--no-simulate",
            "--progress-template", "download:@P %(progress.{status,downloaded_bytes,total_bytes,"
                                   "total_bytes_estimate,speed,eta,filename})j",
            "--print", "before_dl:@T %(requested_formats.:.{filesize,filesize_approx})j",
            "--print", "after_move:@F %(filepath)s",
            "-o", self.temp.replace("%", "%%") + "/video.%(ext)s", "--", self.url]
        self.process = p = self.engine.popen(args, self.profile)
        if self.stopped:
            kill(p)
        errors = []
        reader = threading.Thread(target=lambda: errors.extend(p.stderr), daemon=True)
        reader.start()
        made, parts, done, current, last = None, 0, 0, None, 0
        for line in p.stdout:
            tag, _, rest = line.rstrip("\n").partition(" ")
            if tag == "@T":
                try:
                    sizes = [_size(f) for f in json.loads(rest)]
                    parts = sum(sizes) if sizes and all(sizes) else 0
                except (ValueError, TypeError, AttributeError):
                    parts = 0
            elif tag == "@P":
                try:
                    d = json.loads(rest)
                except ValueError:
                    continue
                if d.get("filename") != current:  # the sound comes after the picture
                    done, current, last = done + last, d.get("filename"), 0
                last = d.get("downloaded_bytes") or last
                total = parts or done + (d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
                percent = min(99.0, 100 * (done + last) / total) if total else None
                speed = d.get("speed") or 0
                left = max(0, total - done - last) / speed if total and speed else None
                self.report(percent, speed, left)
            elif tag == "@F":
                made = rest
        p.wait()
        reader.join(5)
        p.stdout.close()
        p.stderr.close()
        if self.stopped:
            raise Stopped
        if p.returncode or not made or not os.path.exists(made):
            raise explain("".join(errors))
        return made


def clean_leftovers(folder):
    """Removes half-finished files a crash or power cut left behind."""
    for d in glob.glob(os.path.join(glob.escape(folder), f".{APP}-*-*")):
        m = re.fullmatch(rf"\.{APP}-(\d+)-\d+", os.path.basename(d))
        if m and not alive(int(m[1])):
            shutil.rmtree(d, ignore_errors=True)


def browser_profile():
    """The most recently used Firefox-based browser profile (MC-Browser, Firefox, LibreWolf…)."""
    home, found = os.path.expanduser("~"), []
    if sys.platform == "win32":
        bases, patterns = [os.environ.get("APPDATA") or home], ("*/profiles.ini", "*/*/profiles.ini")
    elif sys.platform == "darwin":
        bases, patterns = [os.path.join(home, "Library", "Application Support")], ("*/profiles.ini",)
    else:
        bases = [home] + glob.glob(os.path.join(glob.escape(home), ".var", "app", "*")) + \
            glob.glob(os.path.join(glob.escape(home), "snap", "*", "common"))
        patterns = (".*/profiles.ini", ".*/*/profiles.ini", ".config/*/*/profiles.ini",
                    "config/*/*/profiles.ini")
    for base in bases:
        for pattern in patterns:
            for ini in glob.glob(os.path.join(glob.escape(base), pattern)):
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                try:
                    parser.read(ini, encoding="utf-8")
                except (configparser.Error, UnicodeDecodeError, OSError):
                    continue
                for section in parser.sections():
                    path = parser[section].get("Path")
                    if path:
                        cookies = os.path.join(os.path.dirname(ini), path, "cookies.sqlite")
                        if os.path.isfile(cookies):
                            found.append((os.path.getmtime(cookies), os.path.dirname(cookies)))
    return max(found)[1] if found else None
