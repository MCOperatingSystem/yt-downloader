# SPDX-License-Identifier: GPL-3.0-or-later
"""YT Downloader's window: paste a link, pick a quality, download."""
import json
import os
import subprocess
import sys
import threading
import urllib.request

from PyQt6.QtCore import QObject, QStandardPaths, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
                             QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from . import engine as eng
from .dark_mode import apply_color_scheme

NAME = "YT Downloader"
AT_ONCE = 2
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), eng.APP)
SETTINGS = os.path.join(CONFIG, "settings.json")


def load_settings():
    try:
        with open(SETTINGS) as f:
            s = json.load(f)
            return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(s):
    try:
        os.makedirs(CONFIG, exist_ok=True)
        with open(SETTINGS + ".tmp", "w") as f:
            json.dump(s, f, indent=2)
        os.replace(SETTINGS + ".tmp", SETTINGS)
    except OSError:
        pass  # only forgets the folder next time


def size_text(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB"


def time_text(seconds):
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


class Task(QObject):
    """Runs one function in the background and says how it went."""
    progress = pyqtSignal(object)
    done = pyqtSignal(object)
    failed = pyqtSignal(object)
    stopped = pyqtSignal()

    def __init__(self, work, parent):
        super().__init__(parent)
        self.work = work

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        try:
            signal, args = self.done, (self.work(),)
        except eng.Stopped:
            signal, args = self.stopped, ()
        except eng.EngineError as e:
            signal, args = self.failed, (e,)
        except Exception as e:  # a bug must not leave the window waiting forever
            signal, args = self.failed, (eng.EngineError("That didn't work. Try again.", repr(e)),)
        try:
            signal.emit(*args)
        except RuntimeError:
            pass  # the window was closed meanwhile


class Elided(QLabel):
    """One line of text that ends in … instead of widening the window."""

    def __init__(self, text=""):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set(text)

    def set(self, text):
        self.full = text
        self.setToolTip(text)
        self._fit()

    def _fit(self):
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class Row(QFrame):
    """One download in the list."""

    def __init__(self, window, url, title, choice, what):
        super().__init__()
        self.window_, self.choice, self.state = window, choice, "waiting"
        self.path = None
        self.job = eng.Download(window.engine, url, title, window.folder, choice, self._report)
        self.task = None
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.title = Elided(title)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.what = what
        self.note = QLabel(f"{what} · waiting")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(8)
        self.main = QPushButton()
        self.main.clicked.connect(self._main)
        self.main.hide()
        self.show_file = QPushButton("Show in folder")
        self.show_file.clicked.connect(lambda: show_in_folder(self.path))
        self.show_file.hide()
        self.close_ = QPushButton("Stop")
        self.close_.clicked.connect(self._close)
        text = QVBoxLayout()
        text.addWidget(self.title)
        text.addWidget(self.bar)
        text.addWidget(self.note)
        line = QHBoxLayout(self)
        line.addLayout(text, 1)
        for b in (self.main, self.show_file, self.close_):
            line.addWidget(b)

    def start(self):
        self.state = "running"
        self.note.setText(f"{self.what} · starting")
        self.main.hide()
        self.show_file.hide()
        self.close_.setText("Stop")
        self.bar.show()
        self.bar.setRange(0, 0)
        self.job.profile = self.window_.profile()
        self.task = Task(self._work, self)
        self.task.progress.connect(self._progress)
        self.task.done.connect(self._done)
        self.task.failed.connect(self._failed)
        self.task.stopped.connect(self.window_.next_downloads)
        self.task.start()

    def _work(self):
        return self.window_.with_fresh_engine(self.job.run, lambda: self.job.stopped)

    def _report(self, *args):
        try:
            self.task.progress.emit(args)
        except RuntimeError:
            pass

    def _progress(self, args):
        if self.state != "running":
            return
        percent, speed, left = args
        if percent is None:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(percent * 10))
        if percent is not None and percent >= 99:
            self.bar.setRange(0, 0)
            self.note.setText(f"{self.what} · finishing")
            return
        parts = [self.what]
        if percent is not None:
            parts.append(f"{percent:.0f}%")
        if speed:
            parts.append(f"{speed / 1e6:.1f} MB/s")
        if left is not None:
            parts.append(f"{time_text(left)} left")
        self.note.setText(" · ".join(parts))

    def _done(self, path):
        self.state, self.path = "done", path
        self.bar.hide()
        size = os.path.getsize(path) if os.path.exists(path) else 0
        self.title.set(os.path.basename(path))
        self.note.setText(f"{self.what} · done · {size_text(size)}")
        self.main.setText("Play")
        self.main.show()
        self.show_file.show()
        self.close_.setText("Clear")
        self.window_.next_downloads()

    def _failed(self, error):
        self.state = "failed"
        self.bar.hide()
        self.note.setText(str(error))
        self.note.setToolTip("")
        if error.details:
            print(error.details, file=sys.stderr)
        self.main.setText("Try again")
        self.main.show()
        self.close_.setText("Clear")
        self.window_.next_downloads()

    def _main(self):
        if self.state == "done":
            if os.path.exists(self.path):
                QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))
            else:
                self.note.setText("The file was moved or deleted.")
        else:
            self.state = "waiting"
            self.main.hide()
            self.close_.setText("Stop")
            self.note.setText(f"{self.what} · waiting")
            self.window_.next_downloads()

    def _close(self):
        self.finish()
        self.window_.remove(self)

    def finish(self):
        """Stops it and removes half-finished files; a finished video stays."""
        running = self.state == "running"
        if self.state != "done":
            self.state = "stopped"
            self.job.stop()
            if running and self.job.process:
                try:
                    self.job.process.wait(3)
                except subprocess.TimeoutExpired:
                    pass
            self.job.clean()


def show_in_folder(path):
    """Opens the file manager with the file selected."""
    if sys.platform == "win32":
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
        return
    url = QUrl.fromLocalFile(path).toString(QUrl.ComponentFormattingOption.FullyEncoded)
    try:
        r = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
                            "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                            f"array:string:{url.replace(',', '%2C')}", "string:"], capture_output=True, timeout=5)
        if r.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


class Window(QMainWindow):
    def __init__(self, engine=None):
        super().__init__()
        self.engine = engine or eng.Engine()
        self.settings = load_settings()
        self.rows, self.lookup, self.found, self.pending = [], None, None, None
        self.engine_task = None
        self.setWindowTitle(NAME)
        self.resize(760, 600)

        self.link = QLineEdit()
        self.link.setPlaceholderText("Paste a YouTube link here")
        self.link.setClearButtonEnabled(True)
        self.link.returnPressed.connect(self.look_up)
        self.link.textChanged.connect(self._typed)
        paste = QPushButton(QIcon.fromTheme("edit-paste"), "Paste")
        paste.clicked.connect(self.paste)
        menu = QMenu(self)
        self.sign_in = QAction("Use my browser's YouTube sign-in", self, checkable=True)
        self.sign_in.setToolTip("For age-restricted videos, or when YouTube asks if you're a robot")
        menu.setToolTipsVisible(True)
        self.sign_in.setChecked(bool(self.settings.get("sign_in")))
        self.sign_in.toggled.connect(self._sign_in)
        menu.addAction(self.sign_in)
        menu.addAction("Clear finished downloads", self.clear_finished)
        more = QToolButton()
        more.setText("☰")
        more.setAccessibleName("Menu")
        more.setMenu(menu)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        top = QHBoxLayout()
        top.addWidget(self.link, 1)
        top.addWidget(paste)
        top.addWidget(more)

        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.busy = QProgressBar()
        self.busy.setTextVisible(False)
        self.busy.setMaximumHeight(8)
        self.busy.hide()
        self.retry = QPushButton("Try again")
        self.retry.clicked.connect(self._retry)
        self.retry.hide()
        said = QHBoxLayout()
        said.addWidget(self.message, 1)
        said.addWidget(self.retry)

        self.card = QFrame()
        self.card.setFrameShape(QFrame.Shape.StyledPanel)
        self.picture = QLabel()
        self.picture.setFixedSize(192, 108)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_title = QLabel()
        self.video_title.setTextFormat(Qt.TextFormat.PlainText)
        self.video_title.setWordWrap(True)
        font = self.video_title.font()
        font.setBold(True)
        self.video_title.setFont(font)
        self.about = Elided()
        self.quality = QComboBox()
        self.quality.setAccessibleName("Quality")
        self.go = QPushButton(QIcon.fromTheme("download"), "Download")
        self.go.setDefault(True)
        self.go.clicked.connect(self.download)
        self.whole = QPushButton("Whole playlist…")
        self.whole.clicked.connect(self._whole_playlist)
        pick = QHBoxLayout()
        pick.addWidget(self.quality, 1)
        pick.addWidget(self.go)
        pick.addWidget(self.whole)
        side = QVBoxLayout()
        side.addWidget(self.video_title)
        side.addWidget(self.about)
        side.addStretch()
        side.addLayout(pick)
        inside = QHBoxLayout(self.card)
        inside.addWidget(self.picture)
        inside.addLayout(side, 1)
        self.card.hide()

        self.folder_label = Elided()
        change = QPushButton("Change…")
        change.clicked.connect(self.pick_folder)
        open_folder = QPushButton("Open folder")
        open_folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder)))
        saves = QHBoxLayout()
        saves.addWidget(self.folder_label, 1)
        saves.addWidget(change)
        saves.addWidget(open_folder)

        self.list = QVBoxLayout()
        self.list.addStretch()
        holder = QWidget()
        holder.setLayout(self.list)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(holder)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(top)
        layout.addWidget(self.busy)
        layout.addLayout(said)
        layout.addWidget(self.card)
        layout.addLayout(saves)
        layout.addWidget(scroll, 1)
        self.setCentralWidget(page)

        videos = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
        folder = self.settings.get("folder")
        self.set_folder(folder if folder and os.path.isdir(folder) else videos or os.path.expanduser("~"))
        eng.clean_leftovers(self.folder)
        if not self.engine.ready() or self.engine.update_due():
            self.update_engine()

    # ---- the YouTube part ----

    def update_engine(self):
        if self.engine_task:
            return
        first = not self.engine.ready()
        if first:
            self.say("Getting ready (one time, about 45 MB)…", busy=True)
        task = self.engine_task = Task(
            lambda: self.engine.update(lambda done, total: first and task.progress.emit((done, total))), self)
        task.progress.connect(self._engine_progress)
        task.done.connect(lambda _: self._engine_done(None))
        task.failed.connect(self._engine_done)
        task.start()

    def _engine_progress(self, got):
        done, total = got
        if self.engine_task and not self.engine.ready() and total:
            self.busy.setRange(0, 1000)
            self.busy.setValue(int(1000 * done / total))

    def _engine_done(self, error):
        self.engine_task = None
        if self.engine.ready():
            if self.pending:
                link, self.pending = self.pending, None
                self.look_up(link)
            elif not self.lookup and not self.found:
                self.say("")
            self.next_downloads()
        elif error:
            self.say(str(error), retry=True)

    def with_fresh_engine(self, work, stopped):
        """Runs work; if YouTube changed and there's a newer yt-dlp, gets it and tries once more."""
        try:
            return work()
        except eng.EngineError as e:
            if not e.retry_with_update or stopped():
                raise
            try:
                changed = self.engine.update()
            except eng.EngineError:
                changed = False
            if not changed or stopped():
                raise e
            return work()

    def profile(self):
        return eng.browser_profile() if self.sign_in.isChecked() else None

    def _sign_in(self, on):
        if on and not eng.browser_profile():
            self.sign_in.setChecked(False)
            QMessageBox.information(self, NAME, "Sign in to YouTube in MC-Browser or Firefox first, then turn this on.")
            return
        self.settings["sign_in"] = on
        save_settings(self.settings)

    # ---- the link ----

    def say(self, text, busy=False, retry=False):
        self.message.setText(text)
        self.busy.setVisible(busy)
        if busy:
            self.busy.setRange(0, 0)
        self.retry.setVisible(retry)

    def paste(self):
        self.link.setText(QApplication.clipboard().text().strip())
        self.look_up()

    def _typed(self, text):
        # a pasted link is looked up right away; a half-typed one waits for Enter
        link = eng.clean_link(text)
        if not text.strip():
            self._forget()
        elif link and QApplication.clipboard().text().strip() == text.strip():
            self.look_up()

    def _forget(self):
        if self.lookup:
            self.lookup.stop()
        self.lookup = self.found = self.pending = None
        self.card.hide()
        if self.engine.ready():
            self.say("")

    def _retry(self):
        if not self.engine.ready():
            self.pending = eng.clean_link(self.link.text())
            self.update_engine()
        else:
            self.look_up()

    def look_up(self, link=None):
        link = link or eng.clean_link(self.link.text())
        if not link:
            self.card.hide()
            return self.say("That isn't a link. Copy the video's address from your browser and paste it here."
                            if self.link.text().strip() else "Paste a link first.")
        if self.lookup and self.lookup.link == link:
            return
        self._forget()
        if not self.engine.ready():
            self.pending = link
            return self.update_engine()
        self.say("Looking at the video…", busy=True)
        job = self.lookup = eng.Lookup(self.engine, link, self.profile())
        task = Task(lambda: self.with_fresh_engine(job.run, lambda: job.stopped), self)
        task.done.connect(lambda found: self._found(job, found))
        task.failed.connect(lambda e: self._not_found(job, e))
        task.start()

    def _not_found(self, job, error):
        if job is not self.lookup:
            return
        self.lookup = None
        if error.details:
            print(error.details, file=sys.stderr)
        self.say(str(error), retry=True)

    def _found(self, job, found):
        if job is not self.lookup:
            return
        self.lookup, self.found = None, found
        self.say("YouTube only offered this video in low quality right now. Trying again later may get you more."
                 if found.get("held_back") else "")
        self.video_title.setText(found["title"])
        self.quality.clear()
        self.picture.clear()
        if found["kind"] == "playlist":
            n = len(found["videos"])
            self.about.set(f"Playlist · {n} video{'s' if n != 1 else ''}")
            self.quality.addItem("Best quality", ("best", "Best quality"))
            for res in eng.STEPS[:-1]:
                name = f"{res}p" + (f" ({eng.NAMES[res]})" if res in eng.NAMES else "")
                self.quality.addItem(f"Up to {name}", (res, f"Up to {res}p"))
            self.go.setText("Download all")
            self.picture.hide()
        else:
            self.about.set(" · ".join(x for x in (
                found["channel"], time_text(found["duration"]) if found["duration"] else "") if x))
            for i, q in enumerate(found["qualities"]):
                label = q["label"] + (f" · about {size_text(q['size'])}" if q["size"] else "")
                self.quality.addItem(("Best: " if i == 0 else "") + label, (q["res"], q["label"]))
            self.go.setText("Download")
            self._load_picture(found)
        self.quality.addItem("Sound only (MP3)", ("mp3", "MP3"))
        self.quality.addItem("Sound only (M4A, original quality)", ("m4a", "M4A"))
        self.whole.setVisible(bool(found.get("playlist")))
        self.card.show()
        self.go.setFocus()

    def _load_picture(self, found):
        url = found.get("thumbnail")
        self.picture.setVisible(bool(url))
        if not url:
            return

        def get():
            try:
                with urllib.request.urlopen(url, timeout=15) as r:
                    return r.read(5_000_000)
            except (OSError, ValueError):
                return b""

        def show(data):
            pixmap = QPixmap()
            if found is self.found and pixmap.loadFromData(data):
                ratio = self.devicePixelRatioF()
                pixmap = pixmap.scaled(self.picture.size() * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                pixmap.setDevicePixelRatio(ratio)
                self.picture.setPixmap(pixmap)
        task = Task(get, self)
        task.done.connect(show)
        task.start()

    def _whole_playlist(self):
        self.link.setText(self.found["playlist"])
        self.look_up()

    # ---- downloads ----

    def download(self):
        if not self.found:
            return
        if not (os.path.isdir(self.folder) and os.access(self.folder, os.W_OK)):
            return self.say("Can't save in that folder. Pick another one with Change…")
        choice, what = self.quality.currentData()
        videos = self.found.get("videos") or [{"url": self.found["url"], "title": self.found["title"]}]
        for v in videos:
            row = Row(self, v["url"], v["title"], choice, what)
            self.rows.append(row)
            self.list.insertWidget(self.list.count() - 1, row)
        self.link.clear()
        self.next_downloads()

    def next_downloads(self):
        if not self.engine.ready():
            return
        running = sum(r.state == "running" for r in self.rows)
        for row in self.rows:
            if running >= AT_ONCE:
                break
            if row.state == "waiting":
                row.start()
                running += 1

    def remove(self, row):
        self.rows.remove(row)
        self.list.removeWidget(row)
        row.hide()
        # its background thread may still be finishing, so it's kept until the app closes
        row.setParent(self)
        self.next_downloads()

    def clear_finished(self):
        for row in [r for r in self.rows if r.state in ("done", "failed")]:
            row.finish()
            self.remove(row)

    def set_folder(self, folder):
        self.folder = folder
        home = os.path.expanduser("~")
        shown = "~" + folder[len(home):] if folder == home or folder.startswith(home + "/") else os.path.normpath(folder)
        self.folder_label.set(f"Saves to {shown}")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Where should videos be saved?", self.folder)
        if folder:
            self.set_folder(folder)
            self.settings["folder"] = folder
            save_settings(self.settings)

    def closeEvent(self, event):
        busy = [r for r in self.rows if r.state in ("running", "waiting")]
        if busy:
            n = len(busy)
            box = QMessageBox(QMessageBox.Icon.Question, NAME,
                              f"{n} download{'s are' if n > 1 else ' is'} not finished yet.", parent=self)
            stop = box.addButton("Stop and close", QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton("Keep downloading", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(keep)
            box.exec()
            if box.clickedButton() is not stop:
                return event.ignore()
        if self.lookup:
            self.lookup.stop()
        for row in self.rows:
            row.finish()
        event.accept()


def main():
    app = QApplication(sys.argv)
    apply_color_scheme(app)
    app.setApplicationName(eng.APP)
    app.setApplicationDisplayName(NAME)
    app.setDesktopFileName(eng.APP)
    app.setWindowIcon(QIcon.fromTheme("folder-videos"))
    window = Window()
    window.show()
    links = [a for a in sys.argv[1:] if eng.clean_link(a)]
    if links:
        window.link.setText(links[0])
        window.look_up()
    return app.exec()
