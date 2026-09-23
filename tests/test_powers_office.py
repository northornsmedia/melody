# -*- coding: utf-8 -*-
"""Tests for powers/office.py — Office voice powers (14 powers, trilingual).

Conventions (mirrors tests/test_operators.py):
- unittest + unittest.mock.patch, hermetic: OS side effects
  (actions.do_*, speaker.say, os.startfile, subprocess) are mocked.
- Real filesystem use is restricted to temp dirs via tempfile.
- No network, no TTS, no window focus touches.
"""
import io
import os
import re
import shutil
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import actions
from powers import office


def _all_ids():
    return [p["id"] for p in office.get_powers()]


PHRASES = [
    # (phrase, language, expected power id)
    ("open file report.pdf", "en", "office.file_open"),
    ("move file a.txt to backup", "en", "office.file_move"),
    ("copy report to backup", "en", "office.file_copy"),
    ("rename notes.txt to final notes", "en", "office.file_rename"),
    ("delete old draft", "en", "office.file_delete"),
    ("create new file ideas.txt", "en", "office.file_new"),
    ("make a new folder photos", "en", "office.file_new"),
    ("find file budget", "en", "office.file_find"),
    ("show latest files", "en", "office.file_find"),
    ("zip folder photos", "en", "office.file_zip"),
    ("unzip backup.zip", "en", "office.file_zip"),
    ("read file notes.txt aloud", "en", "office.read_aloud"),
    ("dictate hello new paragraph world", "en", "office.dictate"),
    ("show clipboard history", "en", "office.clipboard"),
    ("paste clip 2", "en", "office.clipboard"),
    ("expand my-address", "en", "office.expand"),
    ("rewrite this formal please confirm", "en", "office.rewrite"),
    ("calculate 2 + 3 * 4", "en", "office.calc"),
    ("convert 100 dollars to rupees", "en", "office.calc"),

    ("report file kholo", "hi_roman", "office.file_open"),
    ("a file ko backup me bhejo", "hi_roman", "office.file_move"),
    ("notes ki copy backup me banao", "hi_roman", "office.file_copy"),
    ("notes ka naam badal kar final kar do", "hi_roman", "office.file_rename"),
    ("purani file hatao", "hi_roman", "office.file_delete"),
    ("nayi file banao ideas", "hi_roman", "office.file_new"),
    ("naya folder banao photos", "hi_roman", "office.file_new"),
    ("budget file dhundo", "hi_roman", "office.file_find"),
    ("photos ko zip karo", "hi_roman", "office.file_zip"),
    ("unzip karo backup", "hi_roman", "office.file_zip"),
    ("notes padh kar sunao", "hi_roman", "office.read_aloud"),
    ("likho namaste naya paragraph duniya", "hi_roman", "office.dictate"),
    ("clipboard itihas dikhao", "hi_roman", "office.clipboard"),
    ("paste karo clip 2", "hi_roman", "office.clipboard"),
    ("mera address likho", "hi_roman", "office.expand"),
    ("ise formal mein likho", "hi_roman", "office.rewrite"),
    ("hisaab karo 2 plus 3", "hi_roman", "office.calc"),
    ("50 dollar ko rupaye me badlo", "hi_roman", "office.calc"),

    ("रिपोर्ट फाइल खोलो", "hi_deva", "office.file_open"),
    ("खोलो नोट्स", "hi_deva", "office.file_open"),
    ("नोट्स को बैकअप में भेजो", "hi_deva", "office.file_move"),
    ("नोट्स की कॉपी बैकअप में बनाओ", "hi_deva", "office.file_copy"),
    ("नोट्स का नाम बदल कर फाइनल कर दो", "hi_deva", "office.file_rename"),
    ("पुरानी फाइल हटाओ", "hi_deva", "office.file_delete"),
    ("नई फाइल बनाओ आइडिया", "hi_deva", "office.file_new"),
    ("फोल्डर बनाओ फोटो", "hi_deva", "office.file_new"),
    ("बजट फाइल ढूंढो", "hi_deva", "office.file_find"),
    ("ताज़ा फाइलें दिखाओ", "hi_deva", "office.file_find"),
    ("फोटो को ज़िप करो", "hi_deva", "office.file_zip"),
    ("अनज़िप करो बैकअप", "hi_deva", "office.file_zip"),
    ("नोट्स पढ़ कर सुनाओ", "hi_deva", "office.read_aloud"),
    ("लिखो नमस्ते नया पैराग्राफ दुनिया", "hi_deva", "office.dictate"),
    ("क्लिपबोर्ड इतिहास दिखाओ", "hi_deva", "office.clipboard"),
    ("पेस्ट करो 2", "hi_deva", "office.clipboard"),
    ("मेरा पता लिखो", "hi_deva", "office.expand"),
    ("इसे औपचारिक में लिखो", "hi_deva", "office.rewrite"),
    ("हिसाब करो 2 जमा 3", "hi_deva", "office.calc"),
    ("100 डॉलर को रुपये में बदलो", "hi_deva", "office.calc"),
]


class PowerShapeTests(unittest.TestCase):
    def test_exactly_14_powers_with_unique_ids(self):
        powers = office.get_powers()
        self.assertEqual(len(powers), 14)
        ids = _all_ids()
        self.assertEqual(len(set(ids)), 14)

    def test_every_power_has_required_shape(self):
        for power in office.get_powers():
            with self.subTest(power=power.get("id")):
                self.assertTrue(power.get("id"))
                phrases = power.get("phrases")
                self.assertIsInstance(phrases, dict)
                for lang in ("en", "hi_roman", "hi_deva"):
                    self.assertIn(lang, phrases)
                    self.assertTrue(phrases[lang],
                                    "no %s phrases for %s" % (lang, power.get("id")))
                    for pat in phrases[lang]:
                        re.compile(pat, re.IGNORECASE)  # must be valid regex
                slots = power.get("slots")
                self.assertIsInstance(slots, dict)
                self.assertTrue(slots)
                for name, spec in slots.items():
                    self.assertTrue((spec or {}).get("question"),
                                    "slot %s of %s needs a question" % (name, power.get("id")))
                    self.assertIsInstance((spec or {}).get("required"), bool)
                self.assertTrue(callable(power.get("run")))
                if "verify" in power:
                    self.assertTrue(callable(power["verify"]))

    def test_expected_ids_present(self):
        ids = set(_all_ids())
        for want in ("office.file_open", "office.file_move", "office.file_copy",
                     "office.file_rename", "office.file_delete", "office.file_new",
                     "office.file_find", "office.file_zip", "office.read_aloud",
                     "office.dictate", "office.clipboard", "office.expand",
                     "office.rewrite", "office.calc"):
            self.assertIn(want, ids)

    def test_get_power_roundtrip(self):
        for pid in _all_ids():
            self.assertEqual(office.get_power(pid)["id"], pid)
        self.assertIsNone(office.get_power("office.nope"))


class PhraseMatchTests(unittest.TestCase):
    def test_phrase_to_id_per_language(self):
        for phrase, lang, want in PHRASES:
            with self.subTest(lang=lang, phrase=phrase):
                self.assertEqual(office.match_command(phrase), want)

    def test_each_language_covers_all_powers(self):
        for lang in ("en", "hi_roman", "hi_deva"):
            covered = {want for _p, lang2, want in PHRASES if lang2 == lang}
            self.assertEqual(covered, set(_all_ids()),
                             "language %s misses: %s" % (lang, set(_all_ids()) - covered))

    def test_unknown_and_empty_match_nothing(self):
        self.assertIsNone(office.match_command("blablah zzz qq zz"))
        self.assertIsNone(office.match_command(""))
        self.assertIsNone(office.match_command(None))


class _TempDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="office_test_")
        office._CLIP_HISTORY.clear()
        office._CLIP_PINNED.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        office._CLIP_HISTORY.clear()
        office._CLIP_PINNED.clear()

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class FileOpRunTests(_TempDirCase):
    def test_new_file_and_folder_ok(self):
        ok, _msg = office.run_power("office.file_new",
                                    {"name": self.path("ideas.txt"), "kind": "file"})
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(self.path("ideas.txt")))
        self.assertTrue(office.verify_power("office.file_new",
                                            {"name": self.path("ideas.txt")}))
        ok, _msg = office.run_power("office.file_new",
                                    {"name": self.path("photos"), "kind": "folder"})
        self.assertTrue(ok)
        self.assertTrue(os.path.isdir(self.path("photos")))

    def test_new_duplicate_and_missing_name_fail(self):
        open(self.path("dup.txt"), "w").close()
        ok, _msg = office.run_power("office.file_new",
                                    {"name": self.path("dup.txt"), "kind": "file"})
        self.assertFalse(ok)
        self.assertFalse(office.run_power("office.file_new", {"name": ""})[0])
        self.assertFalse(office.run_power("office.file_new", {})[0])

    def test_move_copy_rename_delete_roundtrip(self):
        src = self.path("a.txt")
        with io.open(src, "w", encoding="utf-8") as f:
            f.write("hello")
        dest_dir = self.path("backup")
        os.makedirs(dest_dir)
        ok, _msg = office.run_power("office.file_move", {"src": src, "dest": dest_dir})
        self.assertTrue(ok)
        moved = os.path.join(dest_dir, "a.txt")
        self.assertTrue(os.path.isfile(moved))
        self.assertTrue(office.verify_power("office.file_move",
                                            {"src": src, "dest": dest_dir}))
        ok, _msg = office.run_power("office.file_copy",
                                    {"src": moved, "dest": self.path("b.txt")})
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(self.path("b.txt")))
        ok, _msg = office.run_power("office.file_rename",
                                    {"src": self.path("b.txt"), "new_name": "c.txt"})
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(self.path("c.txt")))
        self.assertTrue(office.verify_power("office.file_rename",
                                            {"src": self.path("b.txt"),
                                             "new_name": "c.txt"}))
        ok, _msg = office.run_power("office.file_delete", {"target": self.path("c.txt")})
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(self.path("c.txt")))
        self.assertTrue(office.verify_power("office.file_delete",
                                            {"target": self.path("c.txt")}))

    def test_file_ops_fail_gracefully(self):
        self.assertFalse(office.run_power(
            "office.file_move",
            {"src": self.path("missing.txt"), "dest": self.path("x")})[0])
        self.assertFalse(office.run_power(
            "office.file_copy",
            {"src": self.path("missing.txt"), "dest": self.path("x")})[0])
        self.assertFalse(office.run_power(
            "office.file_rename",
            {"src": self.path("missing.txt"), "new_name": "y"})[0])
        self.assertFalse(office.run_power(
            "office.file_delete", {"target": self.path("missing.txt")})[0])
        self.assertFalse(office.verify_power(
            "office.file_copy",
            {"src": self.path("missing.txt"), "dest": self.path("x")}))

    def test_delete_refuses_protected_locations(self):
        import pathlib
        home = os.path.normpath(os.path.expanduser("~"))
        if os.path.isdir(home):
            ok, msg = office.run_power("office.file_delete", {"target": home})
            self.assertFalse(ok)
            self.assertIn("Refusing", msg)

    def test_open_existing_file_uses_startfile(self):
        target = self.path("doc.txt")
        open(target, "w").close()
        with patch("os.startfile", create=True) as sf:
            ok, _msg = office.run_power("office.file_open", {"target": target})
        self.assertTrue(ok)
        sf.assert_called_once_with(target)
        self.assertTrue(office.verify_power("office.file_open", {"target": target}))

    def test_open_missing_falls_back_then_fails(self):
        with patch("os.startfile", create=True) as sf, \
                patch.object(actions, "do_open", return_value=False) as opened:
            ok, msg = office.run_power("office.file_open",
                                       {"target": self.path("gone.txt")})
        self.assertFalse(ok)
        sf.assert_not_called()
        opened.assert_called_once()
        self.assertIn("not found", msg)


class FindZipTests(_TempDirCase):
    def _seed(self):
        for name in ("budget_2024.txt", "budget_final.txt", "notes.txt"):
            with io.open(self.path(name), "w", encoding="utf-8") as f:
                f.write("x")

    def test_find_by_name(self):
        self._seed()
        ok, msg = office.run_power("office.file_find",
                                   {"query": "budget", "directory": self.tmp})
        self.assertTrue(ok)
        self.assertIn("budget_2024.txt", msg)
        self.assertIn("budget_final.txt", msg)
        self.assertNotIn("notes.txt", msg)
        self.assertTrue(office.verify_power("office.file_find",
                                            {"query": "budget", "directory": self.tmp}))

    def test_find_recent_and_failures(self):
        self._seed()
        ok, msg = office.run_power("office.file_find",
                                   {"recent": True, "directory": self.tmp})
        self.assertTrue(ok)
        self.assertIn("Latest files", msg)
        self.assertFalse(office.run_power(
            "office.file_find",
            {"query": "zzz-nope", "directory": self.tmp})[0])
        self.assertFalse(office.run_power(
            "office.file_find",
            {"query": "budget", "directory": self.path("nope-dir")})[0])
        self.assertFalse(office.verify_power(
            "office.file_find", {"directory": self.path("nope-dir")}))
        self.assertFalse(office.run_power("office.file_find", {})[0])

    def test_zip_unzip_roundtrip(self):
        folder = self.path("photos")
        os.makedirs(folder)
        with io.open(os.path.join(folder, "a.txt"), "w", encoding="utf-8") as f:
            f.write("pic")
        with patch("subprocess.run") as sub:
            ok, _msg = office.run_power("office.file_zip",
                                        {"op": "zip", "source": folder})
            sub.assert_not_called()  # stdlib path, no PowerShell needed
        self.assertTrue(ok)
        zpath = folder + ".zip"
        self.assertTrue(os.path.isfile(zpath))
        self.assertTrue(office.verify_power("office.file_zip",
                                            {"op": "zip", "source": folder}))
        out = self.path("out")
        with patch("subprocess.run") as sub:
            ok, _msg = office.run_power("office.file_zip",
                                        {"op": "unzip", "source": zpath, "dest": out})
            sub.assert_not_called()
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(os.path.join(out, "photos", "a.txt")))

    def test_zip_failures(self):
        self.assertFalse(office.run_power(
            "office.file_zip",
            {"op": "zip", "source": self.path("missing")})[0])
        notzip = self.path("plain.txt")
        with io.open(notzip, "w", encoding="utf-8") as f:
            f.write("not a zip")
        with patch("subprocess.run", side_effect=RuntimeError("no ps")):
            ok, msg = office.run_power("office.file_zip",
                                       {"op": "unzip", "source": notzip})
        self.assertFalse(ok)
        self.assertIn("zip archive", msg)


class ReadAloudTests(_TempDirCase):
    def test_txt_ok(self):
        target = self.path("notes.txt")
        with io.open(target, "w", encoding="utf-8") as f:
            f.write("hello world read me")
        with patch("speaker.say") as say:
            ok, msg = office.run_power("office.read_aloud", {"path": target})
        self.assertTrue(ok)
        say.assert_called_once()
        self.assertIn("hello world read me", say.call_args[0][0])
        self.assertIn("chars", msg)
        self.assertTrue(office.verify_power("office.read_aloud", {"path": target}))

    def _write_docx(self, target):
        xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<w:document xmlns:w="http://schemas.openxmlformats.org/'
               'wordprocessingml/2006/main"><w:body>'
               '<w:p><w:r><w:t>Hello docx world</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>Second line</w:t></w:r></w:p>'
               '</w:body></w:document>')
        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
            zf.writestr("word/document.xml", xml)

    def test_docx_ok_with_honest_note(self):
        target = self.path("doc.docx")
        self._write_docx(target)
        with patch("speaker.say") as say:
            ok, msg = office.run_power("office.read_aloud", {"path": target})
        self.assertTrue(ok)
        say.assert_called_once()
        self.assertIn("Hello docx world", say.call_args[0][0])
        self.assertIn("DOCX text only", msg)

    def _write_pdf(self, target):
        body = ("BT /F1 12 Tf 72 720 Td (Hello PDF world) Tj ET")
        objs = []
        objs.append("1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj")
        objs.append("2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj")
        objs.append("3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj")
        objs.append("4 0 obj << /Length %d >> stream\n%s\nendstream endobj"
                    % (len(body), body))
        pdf = "%PDF-1.4\n" + "\n".join(objs) + "\ntrailer << /Root 1 0 R >>\n"
        with io.open(target, "wb") as f:
            f.write(pdf.encode("latin-1"))

    def test_pdf_ok_with_limits_note(self):
        target = self.path("doc.pdf")
        self._write_pdf(target)
        with patch("speaker.say") as say:
            ok, msg = office.run_power("office.read_aloud", {"path": target})
        self.assertTrue(ok)
        say.assert_called_once()
        self.assertIn("Hello PDF world", say.call_args[0][0])
        self.assertIn("Best-effort", msg)

    def test_read_failures(self):
        self.assertFalse(office.run_power(
            "office.read_aloud", {"path": self.path("missing.txt")})[0])
        self.assertFalse(office.run_power("office.read_aloud", {})[0])
        exe = self.path("run.exe")
        with io.open(exe, "wb") as f:
            f.write(b"\x4d\x5a\x00\x01binary")
        with patch("speaker.say") as say:
            ok, msg = office.run_power("office.read_aloud", {"path": exe})
        self.assertFalse(ok)
        say.assert_not_called()
        self.assertFalse(office.verify_power(
            "office.read_aloud", {"path": self.path("missing.txt")}))


class DictateClipboardExpandTests(_TempDirCase):
    def test_dictate_applies_formatting_then_types(self):
        with patch.object(actions, "do_type") as dtype:
            ok, msg = office.run_power(
                "office.dictate", {"text": "hello new paragraph world bold that"})
        self.assertTrue(ok)
        dtype.assert_called_once()
        typed = dtype.call_args[0][0]
        self.assertIn("\n\n", typed)
        self.assertIn("**world**", typed)
        self.assertIn("chars", msg)

    def test_dictate_heading(self):
        with patch.object(actions, "do_type") as dtype:
            ok, _msg = office.run_power(
                "office.dictate", {"text": "heading weekly report"})
        self.assertTrue(ok)
        self.assertIn("WEEKLY REPORT", dtype.call_args[0][0])

    def test_dictate_empty_fails(self):
        with patch.object(actions, "do_type") as dtype:
            self.assertFalse(office.run_power("office.dictate", {"text": ""})[0])
            self.assertFalse(office.run_power("office.dictate", {})[0])
            dtype.assert_not_called()

    def test_clipboard_push_history_pin_paste(self):
        with patch.object(actions, "do_clipboard", return_value=True) as clip:
            ok, _msg = office.run_power(
                "office.clipboard", {"op": "push", "text": "first line"})
            self.assertTrue(ok)
            ok, _msg = office.run_power(
                "office.clipboard", {"op": "push", "text": "second line"})
            self.assertTrue(ok)
            ok, msg = office.run_power("office.clipboard", {"op": "history"})
            self.assertTrue(ok)
            self.assertIn("second line", msg)
            self.assertIn("first line", msg)
            ok, msg = office.run_power(
                "office.clipboard", {"op": "pin", "index": "2"})
            self.assertTrue(ok)
            self.assertIn("first line", msg)
            # Pinning re-records the entry at the front; entry 1 is now first.
            ok, msg = office.run_power(
                "office.clipboard", {"op": "paste", "index": "1"})
            self.assertTrue(ok)
            self.assertIn("first line", msg)
            self.assertTrue(clip.called)

    def test_clipboard_failures(self):
        with patch("pyperclip.paste", return_value=""):
            self.assertFalse(office.run_power(
                "office.clipboard", {"op": "history"})[0])
            self.assertFalse(office.run_power(
                "office.clipboard", {"op": "paste", "index": "3"})[0])
            self.assertFalse(office.run_power(
                "office.clipboard", {"op": "push", "text": ""})[0])
        self.assertFalse(office.run_power(
            "office.clipboard", {"op": "dance"})[0])

    def test_expand_known_and_unknown(self):
        with patch.object(actions, "do_type") as dtype:
            ok, msg = office.run_power("office.expand", {"key": "my-address"})
        self.assertTrue(ok)
        dtype.assert_called_once()
        self.assertIn("Bengaluru", dtype.call_args[0][0])
        self.assertIn("Expanded my-address", msg)
        self.assertTrue(office.verify_power("office.expand", {"key": "my-address"}))
        self.assertTrue(office.verify_power("office.expand", {"key": "my address"}))
        with patch.object(actions, "do_type"):
            ok, msg = office.run_power("office.expand", {"key": "no-such-key"})
        self.assertFalse(ok)
        self.assertIn("Unknown shortcut", msg)
        self.assertFalse(office.verify_power("office.expand", {"key": "no-such-key"}))
        self.assertFalse(office.run_power("office.expand", {})[0])


class RewriteCalcTests(_TempDirCase):
    def test_rewrite_formal_offline(self):
        import brain
        with patch.object(brain, "is_configured", return_value=False), \
                patch.object(actions, "do_clipboard", return_value=True) as clip:
            ok, msg = office.run_power(
                "office.rewrite", {"text": "i wanna go now", "style": "formal"})
        self.assertTrue(ok)
        clip.assert_called_once()
        rewritten = clip.call_args[0][1]
        self.assertIn("want to", rewritten)
        self.assertIn("offline", msg)

    def test_rewrite_casual_and_shorter_offline(self):
        import brain
        with patch.object(brain, "is_configured", return_value=False), \
                patch.object(actions, "do_clipboard", return_value=True):
            ok, _msg = office.run_power(
                "office.rewrite",
                {"text": "You are not coming today", "style": "casual"})
            self.assertTrue(ok)
            ok, msg = office.run_power(
                "office.rewrite",
                {"text": "Keep this. Drop everything after the point please.",
                 "style": "shorter"})
            self.assertTrue(ok)
            self.assertIn("Keep this.", msg)

    def test_rewrite_uses_brain_when_configured(self):
        import brain
        fake = {"choices": [{"message": {"content": "AI polished text"}}]}
        with patch.object(brain, "is_configured", return_value=True), \
                patch.object(brain, "get_conf",
                             return_value=("key", "model")), \
                patch.object(brain, "_post_gateway_chat",
                             return_value=fake) as gateway, \
                patch.object(actions, "do_clipboard", return_value=True):
            ok, msg = office.run_power(
                "office.rewrite", {"text": "rough draft", "style": "formal"})
        self.assertTrue(ok)
        gateway.assert_called_once()
        self.assertIn("AI polished text", msg)

    def test_rewrite_failures(self):
        import brain
        with patch.object(brain, "is_configured", return_value=False), \
                patch("pyperclip.paste", return_value=""), \
                patch.object(actions, "do_clipboard", return_value=True):
            self.assertFalse(office.run_power("office.rewrite", {})[0])
        self.assertTrue(office.verify_power(
            "office.rewrite", {"text": "something", "style": "formal"}))

    def test_calc_expression_ok_and_fail(self):
        ok, msg = office.run_power("office.calc", {"expression": "2 + 3 * 4"})
        self.assertTrue(ok)
        self.assertIn("14", msg)
        ok, msg = office.run_power("office.calc", {"expression": "2 ** 10"})
        self.assertTrue(ok)
        self.assertIn("1024", msg)
        self.assertFalse(office.run_power(
            "office.calc", {"expression": "import os"})[0])
        self.assertFalse(office.run_power(
            "office.calc", {"expression": "1/0"})[0])
        self.assertFalse(office.run_power("office.calc", {})[0])
        self.assertTrue(office.verify_power("office.calc", {"expression": "2+2"}))
        self.assertFalse(office.verify_power(
            "office.calc", {"expression": "bogus stuff here"}))

    def test_calc_currency_with_offline_note(self):
        ok, msg = office.run_power("office.calc", {
            "amount": "100", "from_unit": "dollars", "to_unit": "rupees"})
        self.assertTrue(ok)
        self.assertIn("INR", msg)
        self.assertIn("Offline", msg)

    def test_calc_units_ok_and_bad_pair_fails(self):
        ok, msg = office.run_power("office.calc", {
            "amount": "5", "from_unit": "km", "to_unit": "mi"})
        self.assertTrue(ok)
        self.assertIn("3.107", msg)
        ok, msg = office.run_power("office.calc", {
            "amount": "32", "from_unit": "f", "to_unit": "c"})
        self.assertTrue(ok)
        self.assertIn("0", msg)
        self.assertFalse(office.run_power("office.calc", {
            "amount": "5", "from_unit": "km", "to_unit": "rupees"})[0])
        self.assertFalse(office.run_power("office.calc", {
            "amount": "abc", "from_unit": "km", "to_unit": "mi"})[0])


class SlotAndDispatchTests(unittest.TestCase):
    def test_missing_slots_reported(self):
        self.assertEqual(office.missing_slots("office.file_move", {"src": "a"}),
                         ["dest"])
        self.assertEqual(office.missing_slots("office.file_move", {}),
                         ["src", "dest"])
        self.assertEqual(office.missing_slots("office.file_move",
                                              {"src": "a", "dest": "b"}), [])
        self.assertEqual(office.missing_slots("office.nope", {}), [])

    def test_run_power_blocks_on_missing_slots_without_touching_os(self):
        with patch("os.startfile", create=True) as sf, \
                patch.object(actions, "do_open") as opened:
            ok, msg = office.run_power("office.file_open", {})
        self.assertFalse(ok)
        self.assertIn("Missing", msg)
        sf.assert_not_called()
        opened.assert_not_called()

    def test_run_power_unknown_id(self):
        ok, _msg = office.run_power("office.nope", {})
        self.assertFalse(ok)
        self.assertFalse(office.verify_power("office.nope", {}))

    def test_verify_defaults_true_when_absent(self):
        self.assertTrue(office.verify_power("office.dictate", {"text": "hi"}))

    def test_run_returns_bool_and_str(self):
        ok, msg = office.run_power("office.calc", {"expression": "1+1"})
        self.assertIsInstance(ok, bool)
        self.assertIsInstance(msg, str)


if __name__ == "__main__":
    unittest.main()


