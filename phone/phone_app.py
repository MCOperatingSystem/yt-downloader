# SPDX-License-Identifier: GPL-3.0-or-later
"""The phone app's side of YT Downloader. engine.py does the work, like on a computer, with two
differences: Android can't start a second Python, so yt-dlp runs inside the app, and QuickJS
(which comes with the app) solves YouTube's JavaScript instead of Deno."""

import argparse
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time

import phone
import engine as eng

os.environ["XDG_DATA_HOME"] = phone.files


class Text:
    """A stream yt-dlp writes to and the engine reads lines from."""

    def __init__(self):
        self.lines, self.part = queue.Queue(), ""

    def write(self, s):
        *whole, self.part = (self.part + s).split("\n")
        for line in whole:
            self.lines.put(line + "\n")

    def flush(self):
        pass

    def isatty(self):
        return False

    def end(self):
        if self.part:
            self.lines.put(self.part)
        self.lines.put(None)

    def __iter__(self):
        while (line := self.lines.get()) is not None:
            yield line

    def close(self):
        pass


class Job:
    """yt-dlp on a thread, looking like the subprocess.Popen the engine expects."""

    def __init__(self, module, args):
        self.returncode, self.stdout, self.stderr, self.stopped = None, Text(), Text(), False
        self.thread = threading.Thread(target=self._run, args=(module, args), daemon=True)
        self.thread.start()

    def _run(self, module, args):
        code = 1
        try:
            asked = module.parse_options(args)
            with module.YoutubeDL(asked.ydl_opts) as ydl:
                quiet = asked.ydl_opts.get("quiet")
                ydl._out_files = argparse.Namespace(out=self.stdout, error=self.stderr, console=None,
                                                    screen=self.stderr if quiet else self.stdout)
                code = ydl.download(asked.urls)
        except SystemExit as e:
            code = e.code or 0
        except KeyboardInterrupt:
            pass
        except BaseException as e:  # noqa: BLE001 (explain() turns it into a sentence)
            self.stderr.write(f"\nERROR: {type(e).__name__}: {e}\n")
        finally:
            self.returncode = 1 if self.stopped else code
            self.stdout.end()
            self.stderr.end()

    def poll(self):
        return self.returncode

    def wait(self):
        self.thread.join()
        return self.returncode

    def communicate(self):
        out = "".join(self.stdout)
        return out, "".join(self.stderr)

    def kill(self):
        self.stopped = True
        if self.thread.is_alive():
            ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self.thread.ident), ctypes.py_object(KeyboardInterrupt))


eng.kill = lambda job: job and job.poll() is None and job.kill()


class Engine(eng.Engine):
    """The app comes with a yt-dlp; newer ones are downloaded like on a computer."""
    module = None

    def _installed(self, name):
        return ["deno-9999"] if name == "deno" else super()._installed(name)      # (QuickJS instead)

    @property
    def ytdlp(self):
        got = super()._installed("yt-dlp")
        return got[-1] if got else None

    def load(self, fresh=False):
        """The newest yt-dlp there is."""
        if self.module and not fresh:
            return self.module
        for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs", "yt_dlp_plugins")]:
            del sys.modules[name]
        sys.path[:] = [p for p in sys.path if not p.startswith(self.root)]
        import yt_dlp
        have = eng.version_key(yt_dlp.version.__version__)
        if self.version and eng.version_key(self.version) > have:
            sys.path.insert(0, self.ytdlp)
            self.module = None
            try:
                for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
                    del sys.modules[name]
                import yt_dlp
            except Exception:  # noqa: BLE001 (a newer one that doesn't start here: the app's own still does)
                sys.path.remove(self.ytdlp)
                for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
                    del sys.modules[name]
                import yt_dlp
        self.module = yt_dlp
        return yt_dlp

    def popen(self, args, profile=None):
        base = ["--ignore-config", "--no-colors", "--js-runtimes", "quickjs:" + phone.program("qjs"),
                "--ffmpeg-location", phone.program("ffmpeg"), "--cache-dir", os.path.join(phone.cache, "yt-dlp"),
                "--socket-timeout", "20"]
        with _loading:
            module = self.load()
        return Job(module, base + args)


_loading = threading.Lock()
engine = Engine()
LOG = os.path.join(phone.files, "downloads.json")
_lock = threading.Lock()
_work = threading.Event()
_items, _running, _lookup, _found, _number = [], {}, None, None, 0


def _problem(e):
    text = str(e)
    if "sign-in" in text:       # there's no browser to borrow a sign-in from here
        text = ("This video is age-restricted. The phone app can't sign in to YouTube, but YT Downloader on a computer can."
                if "age" in text else "YouTube wants to check you're not a robot. Try again later, or on another internet connection.")
    return text


def _again(work):
    """Runs work; if YouTube changed and there's a newer yt-dlp, gets it and tries once more."""
    try:
        return work()
    except eng.EngineError as e:
        if not e.retry_with_update:
            raise
        try:
            changed = engine.update()
        except eng.EngineError:
            changed = False
        if not changed:
            raise
        with _loading:
            engine.load(fresh=True)
        return work()


def look(text):
    """What's at a link."""
    global _lookup, _found
    link = eng.clean_link(text)
    if not link:
        raise phone.Problem("That isn't a link. Copy the video's address and paste it here." if text.strip() else "Paste a link first.")
    if _lookup:
        _lookup.stop()

    def work():
        global _lookup
        _lookup = eng.Lookup(engine, link)
        return _lookup.run()
    try:
        found = _again(work)
    except eng.Stopped:
        return None
    except eng.EngineError as e:
        raise phone.Problem(_problem(e)) from e
    _found = found
    if found["kind"] == "playlist":
        return {"kind": "playlist", "title": found["title"], "count": len(found["videos"]), "first": [v["title"] for v in found["videos"][:30]],
                "limits": [[r, f"Up to {r}p" + (f" ({eng.NAMES[r]})" if r in eng.NAMES else "")] for r in eng.STEPS]}
    return {k: found[k] for k in ("kind", "title", "url", "channel", "duration", "thumbnail", "qualities", "playlist", "held_back")}


def get(choice, what):
    """Puts what look() found in the list of downloads."""
    global _number
    videos = _found.get("videos") or [{"url": _found["url"], "title": _found["title"]}]
    with _lock:
        for v in videos:
            _number += 1
            _items.append({"id": f"{time.time():.0f}-{_number}", "url": v["url"], "title": v["title"], "what": what, "choice": choice, "state": "waiting"})
    _tell()
    _begin()
    return len(videos)


# ---- the list of downloads ----------------------------------------------------------------

def _tell():
    with _lock:
        items = [dict(i) for i in _items]
        keep = [i for i in items if i["state"] in ("done", "failed")][-200:]
    phone.emit("downloads", items[::-1])
    with open(LOG + ".new", "w") as f:
        json.dump(keep, f)
    os.replace(LOG + ".new", LOG)


def _begin():
    if not _work.is_set():
        _work.set()
        threading.Thread(target=_worker, daemon=True).start()


def _worker():
    while True:
        with _lock:
            item = next((i for i in _items if i["state"] == "waiting"), None)
            if not item:
                _work.clear()
                phone.busy(None)
                return
            item.update(state="running", percent=None, speed=0, left=None)
            waiting = sum(i["state"] == "waiting" for i in _items)
        more = f" (then {waiting} more)" if waiting else ""
        phone.busy(item["title"] + more)
        _tell()
        told = [0.0]

        def report(percent, speed, left):
            now = time.time()
            if now - told[0] > 0.4:
                told[0] = now
                item.update(percent=percent, speed=speed, left=left)
                phone.emit("progress", {k: item[k] for k in ("id", "percent", "speed", "left")})
                phone.busy(item["title"] + more, None if percent is None else percent / 100)

        def work():
            job = _running[item["id"]] = eng.Download(engine, item["url"], item["title"], os.path.join(phone.cache, "making"), item["choice"], report)
            return job.run()
        try:
            os.makedirs(os.path.join(phone.cache, "making"), exist_ok=True)
            path = _again(work)
            size = os.path.getsize(path)
            saved = phone.save(path, os.path.basename(path), {"mp3": "audio/mpeg", "m4a": "audio/mp4"}.get(item["choice"], "video/mp4"))
            item.update(state="done", saved=saved, size=size)
        except eng.Stopped:
            with _lock:
                if item in _items:
                    _items.remove(item)
        except eng.EngineError as e:
            print(e.details, file=sys.stderr)
            item.update(state="failed", why=_problem(e))
        except Exception as e:  # noqa: BLE001
            print(repr(e), file=sys.stderr)
            item.update(state="failed", why="Couldn't save the video. Check that the phone has space left and try again.")
        job = _running.pop(item["id"], None)
        if job and item["state"] != "done":
            job.clean()
        _tell()


def stop(id):  # noqa: A002
    """Stops a download, or takes a finished one off the list (the file stays)."""
    job = _running.get(id)
    if job:
        job.stop()
        return
    with _lock:
        _items[:] = [i for i in _items if i["id"] != id]
    _tell()


def again(id):  # noqa: A002
    for i in _items:
        if i["id"] == id and i["state"] == "failed":
            i["state"] = "waiting"
    _tell()
    _begin()


def clear():
    with _lock:
        _items[:] = [i for i in _items if i["state"] not in ("done", "failed")]
    _tell()


def start():
    if not _items and os.path.exists(LOG):
        try:
            with open(LOG) as f:
                _items.extend(json.load(f))
        except ValueError:
            pass
    if not _work.is_set():
        eng.clean_leftovers(os.path.join(phone.cache, "making"))
    if engine.update_due():
        threading.Thread(target=_update, daemon=True).start()
    return [dict(i) for i in _items][::-1]


def _update():
    try:
        if engine.update() and not _work.is_set():
            with _loading:
                engine.load(fresh=True)
    except eng.EngineError as e:
        print("No newer yt-dlp:", e, file=sys.stderr)


def about():
    def first(cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            return ((r.stdout or r.stderr).splitlines() or ["?"])[0]
        except OSError as e:
            return str(e)
    with _loading:
        module = engine.load()
    return {"yt-dlp": module.version.__version__, "FFmpeg": " ".join(first([phone.program("ffmpeg"), "-version"]).split()[:3]),
            "JavaScript": first([phone.program("qjs"), "--help"])}
