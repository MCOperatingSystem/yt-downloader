# SPDX-License-Identifier: GPL-3.0-or-later
import os
import sys
import tempfile
import unittest

here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(here, "..", "src"), here]

import site_ as site  # noqa: E402
from yt_downloader import engine as eng  # noqa: E402


class Links(unittest.TestCase):
    def test_clean_link(self):
        for text, link in [
                ("https://youtu.be/abc", "https://youtu.be/abc"),
                ("  youtube.com/watch?v=abc\n", "https://youtube.com/watch?v=abc"),
                ("Look at this: https://www.youtube.com/watch?v=abc&t=3 lol", "https://www.youtube.com/watch?v=abc&t=3"),
                ("hello", None), ("--exec rm", None), ("file:///etc/passwd", None), ("", None)]:
            self.assertEqual(eng.clean_link(text), link)

    def test_playlist_in(self):
        self.assertEqual(eng.playlist_in("https://www.youtube.com/watch?v=a&list=PL1&index=2"),
                         "https://www.youtube.com/playlist?list=PL1")
        self.assertIsNone(eng.playlist_in("https://www.youtube.com/watch?v=a&list=RDa"))
        self.assertIsNone(eng.playlist_in("https://www.youtube.com/playlist?list=PL1"))
        self.assertIsNone(eng.playlist_in("https://notyoutube.com/watch?v=a&list=PL1"))


class Info(unittest.TestCase):
    def test_qualities(self):
        def v(w, h, codec, fps=30, note=None, size=100, **more):
            return dict(width=w, height=h, vcodec=codec, acodec="none", fps=fps, format_note=note,
                        filesize=size, ext="mp4", **more)
        got = eng.qualities({"formats": [
            {"ext": "mhtml", "vcodec": "none", "acodec": "none", "width": 48, "height": 27},
            {"ext": "m4a", "vcodec": "none", "acodec": "mp4a", "filesize": 10},
            {"ext": "mp4", "vcodec": "avc1", "acodec": "mp4a", "width": 640, "height": 360, "fps": 30},
            v(3840, 1600, "av01", 60, "2160p60", 300),
            v(3840, 1600, "vp9", 60, "2160p60", 500),
            v(3840, 1600, "vp9.2", 60, "2160p60 HDR", 900, dynamic_range="HDR10"),
            v(1080, 1920, "vp9", 30, "1080p", 200)]})
        self.assertEqual([(q["res"], q["label"], q["size"]) for q in got],
                         [(1600, "2160p60 (4K)", 510), (1080, "1080p (Full HD)", 210), (360, "360p", 0)])

    def test_channel_lists(self):
        info = {"entries": [{"title": "Videos", "entries": [{"url": "u1", "title": "One"}, None]},
                            {"entries": [{"url": "u2", "title": "[Private video]"}, {"url": "u3", "id": "x"}]}]}
        self.assertEqual([v["title"] for v in eng._videos(info)], ["One", "x"])

    def test_errors(self):
        for text, part, retry in [
                ("ERROR: [youtube] a: Sign in to confirm your age.", "age-restricted", False),
                ("ERROR: [youtube] a: Sign in to confirm you’re not a bot.", "robot", False),
                ("ERROR: [youtube] a: Private video. Sign in if", "private", False),
                ("ERROR: [youtube] a: Video unavailable", "doesn't exist", False),
                ("ERROR: unable to write data: [Errno 28] No space left on device", "full", False),
                ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "changed", True)]:
            e = eng.explain("WARNING: private video\n" + text)
            self.assertIn(part, str(e))
            self.assertEqual(e.retry_with_update, retry)

    def test_names(self):
        self.assertEqual(eng.safe_name('AC/DC: "Live"? 100%'), "AC DC Live 100%")
        self.assertEqual(eng.safe_name("../.."), "Video")
        self.assertLessEqual(len(eng.safe_name("ж" * 300).encode()), 180)
        with tempfile.TemporaryDirectory() as d:
            a, b = eng.free_name(d, "x", "mp4"), eng.free_name(d, "x", "mp4")
            self.assertNotEqual(a, b)


class RealDownloads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        media = os.path.join(cls.tmp.name, "media")
        os.mkdir(media)
        cls.link = site.serve(media) + "/video.mpd"
        os.environ["XDG_DATA_HOME"] = os.path.join(cls.tmp.name, "data")
        cls.engine = eng.Engine()
        cls.engine.update()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def get(self, choice, title="100% [a] $HOME"):
        folder = tempfile.mkdtemp(dir=self.tmp.name, prefix="50% ")
        seen = []
        try:
            path = eng.Download(self.engine, self.link, title, folder, choice, lambda *a: seen.append(a)).run()
        except eng.EngineError as e:
            self.fail(e.details)
        self.assertEqual(os.listdir(folder), [os.path.basename(path)])
        self.assertTrue(seen)
        return path

    def test_second_update_changes_nothing(self):
        self.assertFalse(self.engine.update())

    def test_lookup(self):
        got = eng.Lookup(self.engine, self.link).run()
        self.assertEqual([q["res"] for q in got["qualities"]], [2160, 1080, 360])

    def test_best_is_4k(self):
        path = self.get("best")
        self.assertTrue(path.endswith("100% [a] $HOME.mp4"))
        self.assertEqual(site.streams(path), {"video": 2160, "audio": "aac"})

    def test_picked_quality(self):
        self.assertEqual(site.streams(self.get(1080))["video"], 1080)
        self.assertEqual(site.streams(self.get(1440))["video"], 1080)  # "up to"

    def test_sound(self):
        self.assertEqual(site.streams(self.get("mp3")), {"audio": "mp3"})
        self.assertEqual(site.streams(self.get("m4a")), {"audio": "aac"})

    def test_missing(self):
        with self.assertRaises(eng.EngineError) as e:
            eng.Lookup(self.engine, self.link + "x").run()
        self.assertIn("no video at that link", str(e.exception))

    def test_stop(self):
        folder = tempfile.mkdtemp(dir=self.tmp.name)
        job = eng.Download(self.engine, self.link, "x", folder, "best")
        job.report = lambda *a: job.stop()  # as soon as it's downloading
        with self.assertRaises(eng.Stopped):
            job.run()
        job.clean()
        self.assertEqual(os.listdir(folder), [])

    def test_unwritable(self):
        with self.assertRaises(eng.EngineError):
            eng.Download(self.engine, self.link, "x", __file__, "best").run()  # not a folder


if __name__ == "__main__":
    unittest.main()
