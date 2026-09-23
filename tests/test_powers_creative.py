"""Tests for powers/creative.py — style follows tests/test_operators.py.

Covers: registry shape + deferred list, trilingual phrase->id matching,
run() ok/fail with OS seams fully mocked, ffmpeg-present/absent branches.
"""
import os
import tempfile
import unittest
from unittest.mock import patch

try:
    from powers import creative
except ImportError:  # fallback: load by file location (namespace-package safe)
    import importlib.util

    _HERE = os.path.dirname(os.path.abspath(__file__))
    _SPEC = importlib.util.spec_from_file_location(
        "powers.creative", os.path.join(_HERE, "..", "powers", "creative.py")
    )
    creative = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(creative)


def _powers_by_id():
    return {p["id"]: p for p in creative.get_powers()}


def _make_image(path, size=(64, 48), color=(200, 30, 30)):
    from PIL import Image

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    img = Image.new("RGB", size, color)
    img.save(path)
    return path


def _make_bytes(path, n=2048):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"v" * n)
    return path


class RegistryShapeTests(unittest.TestCase):
    def test_each_power_has_required_keys(self):
        powers = creative.get_powers()
        self.assertGreaterEqual(len(powers), 10)
        ids = []
        for p in powers:
            self.assertIn("id", p)
            self.assertIn("phrases", p)
            self.assertIn("slots", p)
            self.assertIn("run", p)
            self.assertTrue(callable(p["run"]), p["id"])
            for lang in ("en", "hinglish", "hindi"):
                self.assertIn(lang, p["phrases"], f"{p['id']} missing {lang}")
                self.assertGreater(len(p["phrases"][lang]), 0, f"{p['id']}/{lang} empty")
            for slot, spec in p["slots"].items():
                self.assertIn("question", spec, f"{p['id']}.{slot}")
            if p.get("verify") is not None:
                self.assertTrue(callable(p["verify"]), p["id"])
            ids.append(p["id"])
        self.assertEqual(len(ids), len(set(ids)), "duplicate power ids")

    def test_slots_are_fill_slots_compatible(self):
        for p in creative.get_powers():
            for spec in p["slots"].values():
                self.assertIn("value", spec)

    def test_deferred_items_are_documented_and_absent(self):
        ids = set(_powers_by_id())
        self.assertIn("ai_background_removal", creative.DEFERRED_IDS)
        self.assertIn("freeform_canvas_drag", creative.DEFERRED_IDS)
        for d in creative.REGISTRY_DEFERRED:
            self.assertIn("id", d)
            self.assertIn("reason", d)
            self.assertTrue(d["reason"])
            self.assertNotIn(d["id"], ids)


class PhraseMatchTests(unittest.TestCase):
    def test_every_power_matches_first_phrase_of_every_language(self):
        for p in creative.get_powers():
            for lang, phrases in p["phrases"].items():
                got = creative.match_power_id(phrases[0])
                self.assertEqual(got, p["id"], f"{p['id']}/{lang}: {phrases[0]!r} -> {got!r}")

    def test_hardcoded_trilingual_samples(self):
        cases = [
            ("please start screen recording now", "screen_record_start"),
            ("screen recording shuru karo", "screen_record_start"),
            ("स्क्रीन रिकॉर्डिंग शुरू करो", "screen_record_start"),
            ("stop screen recording", "screen_record_stop"),
            ("screen recording band karo", "screen_record_stop"),
            ("स्क्रीन रिकॉर्डिंग बंद करो", "screen_record_stop"),
            ("make a gif of this", "gif_capture"),
            ("screen ka gif capture karo", "gif_capture"),
            ("गिफ बनाओ", "gif_capture"),
            ("resize my photos", "photo_resize"),
            ("photo resize karo", "photo_resize"),
            ("फोटो रीसाइज करो", "photo_resize"),
            ("watermark my photos", "photo_watermark"),
            ("photo par watermark lagao", "photo_watermark"),
            ("फोटो पर वॉटरमार्क लगाओ", "photo_watermark"),
            ("trim this video", "video_trim"),
            ("video cut karo", "video_trim"),
            ("वीडियो ट्रिम करो", "video_trim"),
            ("merge these videos", "video_merge"),
            ("videos ko jodo", "video_merge"),
            ("वीडियो मर्ज करो", "video_merge"),
            ("compress this video", "video_compress"),
            ("video compress karo", "video_compress"),
            ("वीडियो कंप्रेस करो", "video_compress"),
            ("extract audio from video", "audio_extract"),
            ("video se audio nikalo", "audio_extract"),
            ("वीडियो से ऑडियो निकालो", "audio_extract"),
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(creative.match_power_id(text), want)

    def test_photo_video_convert_disambiguation(self):
        self.assertEqual(creative.match_power_id("convert my photo to png"), "photo_convert")
        self.assertEqual(creative.match_power_id("convert this video to mp4"), "video_convert")

    def test_unknown_and_empty_match_nothing(self):
        self.assertIsNone(creative.match_power_id("what is the weather today"))
        self.assertIsNone(creative.match_power_id(""))
        self.assertIsNone(creative.match_power(None))


class ScreenRecordTests(unittest.TestCase):
    def test_start_ok_sends_gamebar_hotkey(self):
        with patch("powers.creative._hotkey") as hk:
            ok, msg = creative._run_screen_record_start({})
        hk.assert_called_once_with("win", "alt", "r")
        self.assertTrue(ok)
        self.assertIn("Game Bar", msg)

    def test_start_fail_when_hotkey_raises(self):
        with patch("powers.creative._hotkey", side_effect=RuntimeError("no gui")):
            ok, msg = creative._run_screen_record_start({})
        self.assertFalse(ok)
        self.assertIn("Could not start", msg)

    def test_stop_ok_reports_new_clip(self):
        with patch("powers.creative._hotkey") as hk, \
                patch("powers.creative._recent_capture", return_value=r"C:\clips\a.mp4"):
            ok, msg = creative._run_screen_record_stop({})
        hk.assert_called_once_with("win", "alt", "r")
        self.assertTrue(ok)
        self.assertIn("a.mp4", msg)

    def test_stop_ok_without_fresh_clip(self):
        with patch("powers.creative._hotkey"), \
                patch("powers.creative._recent_capture", return_value=None):
            ok, msg = creative._run_screen_record_stop({})
        self.assertTrue(ok)
        self.assertIn("Captures", msg)

    def test_stop_fail_when_hotkey_raises(self):
        with patch("powers.creative._hotkey", side_effect=OSError("denied")):
            ok, msg = creative._run_screen_record_stop({})
        self.assertFalse(ok)

    def test_start_verify_uses_widget_or_file(self):
        by_id = _powers_by_id()
        verify = by_id["screen_record_start"]["verify"]
        self.assertTrue(callable(verify))
        with patch("powers.creative._recent_capture", return_value="x.mp4"):
            self.assertTrue(verify({}))
        with patch("powers.creative._recent_capture", return_value=None), \
                patch("powers.creative._gamebar_widget_present", return_value=False):
            self.assertFalse(verify({}))


class GifCaptureTests(unittest.TestCase):
    def test_gif_ok_with_mocked_frames(self):
        from PIL import Image

        frames = [Image.new("RGB", (32, 24), (i * 20 % 255, 10, 10)) for i in range(4)]
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "clip.gif")
            with patch("powers.creative._grab_frame", side_effect=list(frames)) as grab, \
                    patch("powers.creative.time.sleep"):
                with patch("powers.creative.time.monotonic", side_effect=[0.0, 0.05, 0.1, 0.15, 99.0]):
                    ok, msg = creative._run_gif_capture({"duration": 3, "fps": 8, "output": out})
            self.assertTrue(grab.called)
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.exists(out))
            self.assertIn("clip.gif", msg)

    def test_gif_fail_when_capture_raises(self):
        with patch("powers.creative._grab_frame", side_effect=OSError("no display")), \
                patch("powers.creative.time.sleep"):
            with patch("powers.creative.time.monotonic", side_effect=[0.0, 0.5]):
                ok, msg = creative._run_gif_capture({"duration": 2, "output": "x.gif"})
        self.assertFalse(ok)
        self.assertIn("no GIF saved", msg)

    def test_gif_fail_on_bad_duration(self):
        ok, msg = creative._run_gif_capture({"duration": "forever"})
        self.assertFalse(ok)

    def test_gif_verify_checks_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "c.gif")
            self.assertFalse(creative._verify_gif_capture({"output": out}))
            _make_bytes(out, 100)
            self.assertTrue(creative._verify_gif_capture({"output": out}))


class PhotoBatchTests(unittest.TestCase):
    def test_resize_ok_single_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_image(os.path.join(tmp, "pic.png"), size=(200, 100))
            out = os.path.join(tmp, "out", "small.png")
            ok, msg = creative._run_photo_resize({"src": src, "width": 50, "dest": out})
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.exists(out))
            from PIL import Image

            with Image.open(out) as im:
                self.assertEqual(im.size, (50, 25))

    def test_resize_ok_folder_keeps_aspect_with_default_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(2):
                _make_image(os.path.join(tmp, f"p{i}.jpg"), size=(160, 80))
            ok, msg = creative._run_photo_resize({"src": tmp})
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.exists(os.path.join(tmp, "p0_resized.jpg")))

    def test_resize_fail_no_source(self):
        ok, msg = creative._run_photo_resize({"src": r"C:\nope\nothing.png"})
        self.assertFalse(ok)
        self.assertIn("No photos found", msg)

    def test_resize_fail_missing_param(self):
        ok, msg = creative._run_photo_resize({})
        self.assertFalse(ok)
        self.assertIn("which photo", msg)

    def test_convert_ok_png_to_jpg(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_image(os.path.join(tmp, "a.png"))
            ok, msg = creative._run_photo_convert({"src": src, "format": "jpg"})
            self.assertTrue(ok, msg)
            root, _ = os.path.splitext(src)
            self.assertTrue(os.path.exists(root + "_converted.jpg"))

    def test_convert_fail_bad_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_image(os.path.join(tmp, "a.png"))
            with patch("powers.creative._photo_batch") as batch:
                ok, msg = creative._run_photo_convert({"src": src, "format": "tiff2"})
            self.assertFalse(ok)
            self.assertIn("Unsupported format", msg)
            batch.assert_not_called()

    def test_watermark_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_image(os.path.join(tmp, "w.png"), size=(120, 60))
            out = os.path.join(tmp, "w_out.png")
            ok, msg = creative._run_photo_watermark({"src": src, "text": "Test", "dest": out})
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.exists(out))

    def test_watermark_fail_no_photos(self):
        ok, _ = creative._run_photo_watermark({"src": r"C:\nope\folder"})
        self.assertFalse(ok)


def _touch_dest_factory():
    """Fake _ffmpeg_run that materialises the dest file (last arg)."""

    def _fake(args, timeout=180):
        dest = str(args[-1])
        _make_bytes(dest, 512)
        return ""

    return _fake


_VIDEO_OPS = [
    ("video_trim", {"start": "1", "duration": "2"}),
    ("video_merge", {}),  # sources/dest filled per-test
    ("video_convert", {"format": "mp4"}),
    ("video_compress", {}),
    ("audio_extract", {}),
]


class VideoFfmpegTests(unittest.TestCase):
    def _run_power(self, pid, params):
        return _powers_by_id()[pid]["run"](params)

    def test_present_branch_runs_ffmpeg_and_verifies(self):
        for pid, extra in _VIDEO_OPS:
            with self.subTest(power=pid), tempfile.TemporaryDirectory() as tmp:
                if pid == "video_merge":
                    s1 = _make_bytes(os.path.join(tmp, "a.mp4"))
                    s2 = _make_bytes(os.path.join(tmp, "b.mp4"))
                    params = {"sources": [s1, s2], "dest": os.path.join(tmp, "m.mp4")}
                else:
                    src = _make_bytes(os.path.join(tmp, "in.mp4"))
                    params = dict({"src": src, "dest": os.path.join(tmp, "out.mp4")}, **extra)
                with patch("powers.creative._has_ffmpeg", return_value=True), \
                        patch("powers.creative._ffmpeg_run", side_effect=_touch_dest_factory()) as ff:
                    ok, msg = self._run_power(pid, params)
                self.assertTrue(ok, f"{pid}: {msg}")
                self.assertTrue(ff.called)

    def test_absent_branch_falls_back_without_faking(self):
        for pid, extra in _VIDEO_OPS:
            with self.subTest(power=pid), tempfile.TemporaryDirectory() as tmp:
                if pid == "video_merge":
                    s1 = _make_bytes(os.path.join(tmp, "a.mp4"))
                    s2 = _make_bytes(os.path.join(tmp, "b.mp4"))
                    params = {"sources": [s1, s2], "dest": os.path.join(tmp, "m.mp4")}
                else:
                    src = _make_bytes(os.path.join(tmp, "in.mp4"))
                    params = dict({"src": src, "dest": os.path.join(tmp, "out.mp4")}, **extra)
                with patch("powers.creative._has_ffmpeg", return_value=False), \
                        patch("powers.creative._ffmpeg_run") as ff, \
                        patch("powers.creative._open_fallback_editor",
                              return_value=(True, "Clipchamp")) as fb:
                    ok, msg = self._run_power(pid, params)
                self.assertFalse(ok, pid)  # never claim success without ffmpeg
                self.assertIn("ffmpeg", msg.lower())
                self.assertIn("Clipchamp", msg)
                ff.assert_not_called()
                fb.assert_called_once()
                self.assertFalse(os.path.exists(params["dest"]))

    def test_ffmpeg_error_is_reported_truthfully(self):
        for pid, extra in _VIDEO_OPS:
            with self.subTest(power=pid), tempfile.TemporaryDirectory() as tmp:
                if pid == "video_merge":
                    s1 = _make_bytes(os.path.join(tmp, "a.mp4"))
                    s2 = _make_bytes(os.path.join(tmp, "b.mp4"))
                    params = {"sources": [s1, s2], "dest": os.path.join(tmp, "m.mp4")}
                else:
                    src = _make_bytes(os.path.join(tmp, "in.mp4"))
                    params = dict({"src": src, "dest": os.path.join(tmp, "out.mp4")}, **extra)
                with patch("powers.creative._has_ffmpeg", return_value=True), \
                        patch("powers.creative._ffmpeg_run", side_effect=RuntimeError("boom")):
                    ok, msg = self._run_power(pid, params)
                self.assertFalse(ok, pid)
                self.assertIn("boom", msg)

    def test_trim_missing_file_never_touches_ffmpeg(self):
        with patch("powers.creative._ffmpeg_run") as ff:
            ok, msg = _powers_by_id()["video_trim"]["run"]({"src": r"C:\nope\v.mp4"})
        self.assertFalse(ok)
        self.assertIn("not found", msg)
        ff.assert_not_called()

    def test_merge_needs_two_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            only = _make_bytes(os.path.join(tmp, "only.mp4"))
            ok, _ = _powers_by_id()["video_merge"]["run"]({"sources": [only]})
            self.assertFalse(ok)


class AudioExtractTests(unittest.TestCase):
    def test_extract_defaults_to_mp3_beside_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_bytes(os.path.join(tmp, "clip.mp4"))
            with patch("powers.creative._has_ffmpeg", return_value=True), \
                    patch("powers.creative._ffmpeg_run", side_effect=_touch_dest_factory()):
                ok, msg = _powers_by_id()["audio_extract"]["run"]({"src": src})
            self.assertTrue(ok, msg)
            root, _ = os.path.splitext(src)
            self.assertTrue(os.path.exists(root + "_audio.mp3"))

    def test_extract_missing_source(self):
        with patch("powers.creative._ffmpeg_run") as ff:
            ok, _ = _powers_by_id()["audio_extract"]["run"]({"src": ""})
        self.assertFalse(ok)
        ff.assert_not_called()


if __name__ == "__main__":
    unittest.main()
