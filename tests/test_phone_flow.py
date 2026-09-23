import queue
import time
import unittest
from unittest.mock import patch

import phone_server


class PhoneCommandFlowTests(unittest.TestCase):
    def setUp(self):
        with phone_server._VOICE_LOCK:
            phone_server._VOICE_PENDING = None
            phone_server._VOICE_TIMER = None
            phone_server._VOICE_GENERATION = 0
            phone_server._RECENT_VOICE_COMMANDS.clear()
        while True:
            try:
                phone_server._COMMAND_QUEUE.get_nowait()
                phone_server._COMMAND_QUEUE.task_done()
            except queue.Empty:
                break

    def test_growing_voice_fragments_merge_to_one_command(self):
        timers = []

        class FakeTimer:
            def __init__(self, _delay, fn, args=()):
                self.fn, self.args, self.daemon = fn, args, False
                timers.append(self)

            def start(self):
                pass

            def cancel(self):
                pass

        with patch.object(phone_server, "_ensure_command_worker"), \
                patch.object(phone_server.threading, "Timer", FakeTimer):
            phone_server.enqueue_command("make", "voice")
            phone_server.enqueue_command("make this", "voice")
            phone_server.enqueue_command("make this window full screen", "voice")

        self.assertEqual(phone_server._VOICE_PENDING, "make this window full screen")
        timers[-1].fn(*timers[-1].args)
        self.assertEqual(
            phone_server._COMMAND_QUEUE.get_nowait(),
            ("make this window full screen", "voice"),
        )

    def test_finalized_voice_command_does_not_get_second_debounce(self):
        with patch.object(phone_server, "_ensure_command_worker"):
            status = phone_server.enqueue_command("open chrome", "voice_final")
        self.assertEqual(status, "queued")
        self.assertEqual(phone_server._COMMAND_QUEUE.get_nowait(), ("open chrome", "voice_final"))

    def test_manual_commands_are_queued_individually(self):
        with patch.object(phone_server, "_ensure_command_worker"):
            phone_server.enqueue_command("volume up", "quick")
            phone_server.enqueue_command("volume up", "quick")
        self.assertEqual(phone_server._COMMAND_QUEUE.qsize(), 2)

    def test_prefix_merger_rejects_unrelated_commands(self):
        self.assertEqual(
            phone_server._merge_growing_command("open", "open chrome"), "open chrome"
        )
        self.assertIsNone(phone_server._merge_growing_command("open chrome", "volume up"))


class ServerTranscribeTests(unittest.TestCase):
    def setUp(self):
        self._day = phone_server._DG_DAY
        self._count = phone_server._DG_COUNT
        phone_server._DG_DAY = "2000-01-01"
        phone_server._DG_COUNT = 0

    def tearDown(self):
        phone_server._DG_DAY = self._day
        phone_server._DG_COUNT = self._count

    def test_transcribe_uses_shared_key_with_multi_language(self):
        with patch("main.transcribe_deepgram", return_value="open notepad") as dg, \
                patch("main.get_deepgram_key", return_value="k"):
            self.assertEqual(phone_server.transcribe_phone_audio(b"RIFF...."), "open notepad")
            _, kwargs = dg.call_args
            self.assertEqual(kwargs.get("language"), "multi")

    def test_transcribe_empty_key_never_calls_network(self):
        with patch("main.transcribe_deepgram") as dg, \
                patch("main.get_deepgram_key", return_value=""):
            self.assertEqual(phone_server.transcribe_phone_audio(b"RIFF...."), "")
            dg.assert_not_called()

    def test_transcribe_empty_audio_skips_everything(self):
        with patch("main.transcribe_deepgram") as dg, \
                patch("main.get_deepgram_key") as gk:
            self.assertEqual(phone_server.transcribe_phone_audio(b""), "")
            dg.assert_not_called()
            gk.assert_not_called()

    def test_transcribe_gateway_error_returns_empty(self):
        with patch("main.transcribe_deepgram", side_effect=Exception("boom")), \
                patch("main.get_deepgram_key", return_value="k"):
            self.assertEqual(phone_server.transcribe_phone_audio(b"RIFF...."), "")

    def test_daily_counter_increments(self):
        with patch("main.transcribe_deepgram", return_value="hi"), \
                patch("main.get_deepgram_key", return_value="k"):
            phone_server.transcribe_phone_audio(b"a")
            phone_server.transcribe_phone_audio(b"b")
            self.assertEqual(phone_server._DG_COUNT, 2)


if __name__ == "__main__":
    unittest.main()
