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


if __name__ == "__main__":
    unittest.main()
