# SPDX-License-Identifier: GPL-3.0-or-later
"""Uses the real window like a person: first start, paste a link, download the best quality.
Run: QT_QPA_PLATFORM=offscreen python3 tests/smoke.py [the app's lib folder] [screenshot folder]"""
import os
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "src"), here]
home = os.environ["HOME"] = tempfile.mkdtemp()
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_VIDEOS_DIR"):
    os.environ.pop(name, None)

import site_ as site  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from yt_downloader import app  # noqa: E402

media = tempfile.mkdtemp()
link = site.serve(media) + "/video.mpd"
qa = QApplication(sys.argv[:1])
w = app.Window()
w.show()


def wait(what, ready, seconds=180):
    end = time.time() + seconds
    while not ready():
        assert time.time() < end, f"{what}: took too long. Window says: {w.message.text()!r}"
        qa.processEvents()
        time.sleep(0.02)


def shot(name):
    if len(sys.argv) > 2:
        w.grab().save(os.path.join(sys.argv[2], name + ".png"))


w.link.setText("not a link")
w.look_up()
assert "isn't a link" in w.message.text()
w.link.setText(link)
w.look_up()  # before the YouTube part is there: must wait for it, then carry on by itself
wait("looking up", lambda: w.found)
assert w.quality.itemText(0).startswith("Best: 2160p"), w.quality.itemText(0)
shot("found")
w.download()
w.link.setText(link)
w.look_up()
wait("looking up again", lambda: w.found)
w.quality.setCurrentIndex(w.quality.count() - 1)
w.download()
wait("downloading", lambda: all(r.state in ("done", "failed") for r in w.rows))
shot("done")
assert [r.state for r in w.rows] == ["done", "done"], [r.note.text() for r in w.rows]
assert site.streams(w.rows[0].path) == {"video": 2160, "audio": "aac"}
assert site.streams(w.rows[1].path) == {"audio": "aac"}
w.clear_finished()
assert not w.rows and len([f for f in os.listdir(w.folder) if f.endswith((".mp4", ".m4a"))]) == 2
w.close()
print("window ok")
