"""Hermetic tests for Melody STT Enhancement Program.
Strictly zero live microphone or network side-effects.
"""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import actions
from actions import CONFIG
import main
import stt_filter
import stt_vocab

_STT_PATCHERS = []


def setUpModule():
    def _block(target_name):
        def _guarded(*args, **kwargs):
            raise AssertionError(f"Hermetic test violation: {target_name} attempted without mock in unit tests!")
        return _guarded

    # Block live network and speech synthesis
    _STT_PATCHERS.append(patch("urllib.request.urlopen", side_effect=_block("urllib.request.urlopen")))
    _STT_PATCHERS.append(patch("speaker.say", side_effect=_block("speaker.say")))
    _STT_PATCHERS.append(patch("time.sleep", return_value=None))

    # Block real sounddevice hardware
    try:
        import sounddevice as sd
        _STT_PATCHERS.append(patch.object(sd, "InputStream", side_effect=_block("sounddevice.InputStream")))
        _STT_PATCHERS.append(patch.object(sd, "OutputStream", side_effect=_block("sounddevice.OutputStream")))
        _STT_PATCHERS.append(patch.object(sd, "RawInputStream", side_effect=_block("sounddevice.RawInputStream")))
        _STT_PATCHERS.append(patch.object(sd, "Stream", side_effect=_block("sounddevice.Stream")))
        _STT_PATCHERS.append(patch.object(sd, "rec", side_effect=_block("sounddevice.rec")))
        _STT_PATCHERS.append(patch.object(sd, "play", side_effect=_block("sounddevice.play")))
    except ImportError:
        pass

    # Block focus-reading OS primitives
    try:
        import win32gui
        _STT_PATCHERS.append(patch("win32gui.GetForegroundWindow", side_effect=_block("win32gui.GetForegroundWindow")))
        _STT_PATCHERS.append(patch("win32gui.GetWindowText", side_effect=_block("win32gui.GetWindowText")))
    except ImportError:
        pass
    try:
        import pygetwindow as gw
        _STT_PATCHERS.append(patch.object(gw, "getActiveWindow", side_effect=_block("pygetwindow.getActiveWindow")))
    except ImportError:
        pass

    for p in _STT_PATCHERS:
        p.start()


def tearDownModule():
    for p in reversed(_STT_PATCHERS):
        try:
            p.stop()
        except Exception:
            pass


class SharedVocabularyTests(unittest.TestCase):
    """Test single source of truth vocab.json and synchronization across all 5 engines."""

    def test_shared_vocabulary_generation(self):
        whisper_p = stt_vocab.get_whisper_prompt(multilingual=True)
        groq_p = stt_vocab.get_groq_prompt(multilingual=True)
        vosk_g = stt_vocab.get_vosk_grammar()
        azure_pl = stt_vocab.get_azure_phrase_list()
        dg_kw = stt_vocab.get_deepgram_keywords()

        self.assertIn("Melody", whisper_p)
        self.assertIn("Melody", groq_p)
        self.assertIn("melody", vosk_g)
        self.assertTrue(any("melody" in p.lower() for p in azure_pl))
        self.assertTrue(any("melody:3" in k.lower() for k in dg_kw))

        # Check Hinglish synchronization
        self.assertIn("chrome kholo", whisper_p)
        self.assertIn("chrome kholo", groq_p)
        self.assertTrue(any("chrome" in g for g in vosk_g))
        self.assertTrue(any("kholo" in p for p in azure_pl))
        self.assertTrue(any("kholo:2" in k.lower() for k in dg_kw))

    def test_adding_one_word_updates_all_engines(self):
        """Done-check: adding one word updates all engines (diff shows 1 source)."""
        vocab_data = stt_vocab.load_vocab()
        custom_vocab = dict(vocab_data)
        custom_word = "supercalifragilistic"
        custom_vocab["core_commands"] = list(custom_vocab.get("core_commands", [])) + [custom_word]

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(custom_vocab, tf)
            tf_path = tf.name

        try:
            whisper_p = stt_vocab.get_whisper_prompt(vocab_path=tf_path)
            groq_p = stt_vocab.get_groq_prompt(vocab_path=tf_path)
            vosk_g = stt_vocab.get_vosk_grammar(vocab_path=tf_path)
            azure_pl = stt_vocab.get_azure_phrase_list(vocab_path=tf_path)
            dg_kw = stt_vocab.get_deepgram_keywords(vocab_path=tf_path)

            self.assertIn(custom_word, whisper_p)
            self.assertIn(custom_word, vosk_g)
            self.assertIn(custom_word, azure_pl)
            self.assertIn(f"{custom_word}:2", dg_kw)
        finally:
            try:
                os.remove(tf_path)
            except Exception:
                pass


class HallucinationFilterTests(unittest.TestCase):
    """Test unified post-transcription filter against silence hallucinations and noise."""

    def test_drops_10_silence_hallucinations(self):
        junk_inputs = [
            "Thanks for watching.",
            "thank you for watching!",
            "Please subscribe to my channel",
            "Subscribe",
            "Subtitles by Northon",
            "Like and subscribe!",
            "Bye bye",
            "watching",
            "Thank you.",
            "See you next time.",
            "[Music]",
            "   ...   ",
            "you you you you",
            "the the the",
        ]
        for junk in junk_inputs:
            res = stt_filter.filter_hallucination(junk)
            self.assertIsNone(res, f"Expected junk '{junk}' to be dropped, got: {res!r}")

    def test_passes_valid_commands(self):
        valid_commands = [
            "melody open notepad",
            "melody type hello world",
            "melody press enter",
            "melody close window",
            "melody volume up",
            "melody chrome kholo",
            "suno melody, gaana bajao",
            "scroll down",
        ]
        for cmd in valid_commands:
            res = stt_filter.filter_hallucination(cmd)
            self.assertIsNotNone(res, f"Expected valid command '{cmd}' to pass")
            self.assertEqual(res.lower(), cmd.lower())

    def test_segment_metadata_thresholds(self):
        class MockSegment:
            def __init__(self, no_speech=0.1, logprob=-0.2, compression=1.2):
                self.no_speech_prob = no_speech
                self.avg_logprob = logprob
                self.compression_ratio = compression

        # Healthy segment -> passes
        good_seg = MockSegment(no_speech=0.05, logprob=-0.3)
        self.assertIsNotNone(stt_filter.filter_hallucination("open notepad", segments=[good_seg]))

        # High silence / no speech -> dropped
        silent_seg = MockSegment(no_speech=0.85, logprob=-0.3)
        self.assertIsNone(stt_filter.filter_hallucination("open notepad", segments=[silent_seg]))

        # Very low confidence logprob -> dropped
        low_conf_seg = MockSegment(no_speech=0.1, logprob=-1.8)
        self.assertIsNone(stt_filter.filter_hallucination("open notepad", segments=[low_conf_seg]))

        # Compression ratio loop -> dropped
        loop_seg = MockSegment(compression=2.9)
        self.assertIsNone(stt_filter.filter_hallucination("open notepad", segments=[loop_seg]))


class DeepgramAutoPreferenceAndRoutingTests(unittest.TestCase):
    """Test stt_preference=auto routing to Deepgram with silent fallback to local Whisper."""

    @patch("main.is_deepgram_reachable", return_value=True)
    @patch("main.run_voice_deepgram")
    @patch("main.run_voice_whisper")
    def test_key_present_and_online_routes_to_deepgram(self, mock_whisper, mock_deepgram, mock_reachable):
        with patch.dict(CONFIG, {"stt_preference": "auto", "deepgram": {"key": "dg_test123"}}):
            main.run_voice_mode(engine=None)
            mock_deepgram.assert_called_once()
            mock_whisper.assert_not_called()

    @patch("main.run_voice_deepgram")
    @patch("main.run_voice_whisper")
    def test_key_absent_routes_to_whisper_silently(self, mock_whisper, mock_deepgram):
        with patch.dict(CONFIG, {"stt_preference": "auto", "deepgram": {"key": ""}}):
            with patch.dict(os.environ, {"DEEPGRAM_API_KEY": ""}):
                main.run_voice_mode(engine=None)
                mock_whisper.assert_called_once()
                mock_deepgram.assert_not_called()

    @patch("main.is_deepgram_reachable", return_value=False)
    @patch("main.run_voice_deepgram")
    @patch("main.run_voice_whisper")
    def test_airplane_mode_routes_to_whisper_silently(self, mock_whisper, mock_deepgram, mock_reachable):
        with patch.dict(CONFIG, {"stt_preference": "auto", "deepgram": {"key": "dg_test123"}}):
            main.run_voice_mode(engine=None)
            mock_whisper.assert_called_once()
            mock_deepgram.assert_not_called()

    @patch("main.run_voice_deepgram")
    @patch("main.run_voice_whisper")
    @patch("main.run_voice_groq")
    @patch("main.run_voice_vosk")
    def test_cli_engine_override_strictly_wins(self, mock_vosk, mock_groq, mock_whisper, mock_deepgram):
        with patch.dict(CONFIG, {"stt_preference": "auto", "deepgram": {"key": "dg_test123"}}):
            # Explicit --engine whisper wins
            main.run_voice_mode(engine="whisper")
            mock_whisper.assert_called_once()
            mock_deepgram.assert_not_called()

            # Explicit --engine groq wins
            main.run_voice_mode(engine="groq")
            mock_groq.assert_called_once()
            mock_deepgram.assert_not_called()

            # Explicit --engine deepgram wins
            main.run_voice_mode(engine="deepgram")
            mock_deepgram.assert_called_once()

            # Explicit --engine vosk wins
            main.run_voice_mode(engine="vosk")
            mock_vosk.assert_called_once()


class DeepgramTranscriptParsingAndPayloadTests(unittest.TestCase):
    """Test REST response parsing for valid, empty, nonsense, error payloads, and timeouts."""

    def test_mocked_http_response_transcript_parsing(self):
        fake_payload = {
            "results": {
                "channels": [
                    {
                        "alternatives": [
                            {
                                "transcript": "melody open notepad",
                                "confidence": 0.982
                            }
                        ]
                    }
                ]
            }
        }
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps(fake_payload).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp

        with patch("urllib.request.urlopen", return_value=fake_resp):
            text = main.transcribe_deepgram(b"RIFFdummywav", key="test_key", model="nova-3", language="auto")
            self.assertEqual(text, "melody open notepad")

    def test_empty_channels_returns_empty_string(self):
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps({"results": {"channels": []}}).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp

        with patch("urllib.request.urlopen", return_value=fake_resp):
            text = main.transcribe_deepgram(b"RIFFdummywav", key="test_key")
            self.assertEqual(text, "")

    def test_empty_alternatives_returns_empty_string(self):
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps({"results": {"channels": [{"alternatives": []}]}}).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp

        with patch("urllib.request.urlopen", return_value=fake_resp):
            text = main.transcribe_deepgram(b"RIFFdummywav", key="test_key")
            self.assertEqual(text, "")

    def test_nonsense_or_malformed_payload_returns_empty_string(self):
        fake_resp = MagicMock()
        fake_resp.__enter__.return_value = fake_resp

        # Non-JSON content
        fake_resp.read.return_value = b"<html>502 Bad Gateway</html>"
        with patch("urllib.request.urlopen", return_value=fake_resp):
            text = main.transcribe_deepgram(b"RIFFdummywav", key="test_key")
            self.assertEqual(text, "")

        # Error JSON format without results
        fake_resp.read.return_value = json.dumps({"err_code": "INVALID_QUERY_PARAMETER"}).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=fake_resp):
            text = main.transcribe_deepgram(b"RIFFdummywav", key="test_key")
            self.assertEqual(text, "")

    def test_empty_key_skips_network(self):
        # Must return empty string immediately without attempting urlopen
        text = main.transcribe_deepgram(b"RIFFdummywav", key="")
        self.assertEqual(text, "")

    def test_keyterms_and_language_auto_encoded_in_url(self):
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps({"results": {"channels": [{"alternatives": [{"transcript": "ok"}]}]}}).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp

        with patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
            main.transcribe_deepgram(
                b"RIFFdummywav",
                key="test_key_abc",
                model="nova-3",
                language="auto",
                smart_format=True,
                keywords=["melody:3", "notepad:2"],
            )
            self.assertEqual(mock_open.call_count, 1)
            req = mock_open.call_args[0][0]
            url = req.full_url
            self.assertTrue(url.startswith("https://api.deepgram.com/v1/listen?"))
            self.assertIn("model=nova-3", url)
            self.assertIn("smart_format=true", url)
            self.assertIn("detect_language=true", url)
            self.assertIn("keyterm=melody%3A3", url)
            self.assertIn("keyterm=notepad%3A2", url)
            self.assertEqual(req.headers.get("Authorization"), "Token test_key_abc")
            self.assertEqual(req.headers.get("Content-type"), "audio/wav")

    def test_explicit_language_encoded_in_url(self):
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps({"results": {"channels": [{"alternatives": [{"transcript": "ok"}]}]}}).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp

        with patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
            main.transcribe_deepgram(
                b"RIFFdummywav",
                key="test_key_abc",
                model="nova-3",
                language="hi",
                smart_format=False,
            )
            req = mock_open.call_args[0][0]
            url = req.full_url
            self.assertIn("language=hi", url)
            self.assertNotIn("detect_language", url)


class DeepgramHermeticBarrierTests(unittest.TestCase):
    """Verify that unmocked live network calls to Deepgram are blocked and fail loudly."""

    def test_unmocked_deepgram_api_call_raises_assertion_error(self):
        import urllib.request
        with self.assertRaises(AssertionError) as ctx:
            req = urllib.request.Request("https://api.deepgram.com/v1/listen")
            urllib.request.urlopen(req)
        self.assertIn("Hermetic test violation: urllib.request.urlopen", str(ctx.exception))

    def test_unmocked_is_deepgram_reachable_fails_loudly_under_hermetic_guard(self):
        # Under unmocked urlopen, is_deepgram_reachable must raise AssertionError
        with self.assertRaises(AssertionError) as ctx:
            main.is_deepgram_reachable()
        self.assertIn("Hermetic test violation", str(ctx.exception))


class MicAutoSelectTests(unittest.TestCase):
    """Test mic auto-selection probe logic and override priorities."""

    @patch("sounddevice.query_devices")
    @patch("sounddevice.rec")
    @patch("sounddevice.wait")
    def test_auto_selects_optimal_mic(self, mock_wait, mock_rec, mock_query):
        import numpy as np
        # 3 microphones: 0 is muted (RMS~5), 1 is healthy (RMS~800), 2 is clipping (peak~32700)
        mock_query.return_value = [
            {"name": "Quiet Mic", "max_input_channels": 1},
            {"name": "Studio Mic", "max_input_channels": 2},
            {"name": "Distorted Mic", "max_input_channels": 1},
        ]

        def _fake_rec(frames, samplerate=16000, channels=1, dtype="int16", device=None):
            if device == 0:
                data = np.full((frames, channels), 5, dtype=np.int16)
            elif device == 1:
                data = np.random.randint(-1200, 1200, size=(frames, channels), dtype=np.int16)
            else:
                data = np.full((frames, channels), 32700, dtype=np.int16)
            mock_obj = MagicMock()
            mock_obj.flatten.return_value = data.flatten()
            return mock_obj

        mock_rec.side_effect = _fake_rec
        with patch.dict(CONFIG, {"mic_device": None}):
            winner = main.auto_select_mic(probe_seconds=0.1)
            self.assertEqual(winner, 1, "Expected Studio Mic (index 1) to be chosen")

    def test_cli_or_config_override_bypasses_probe(self):
        with patch.dict(CONFIG, {"mic_device": 3}):
            with patch("sounddevice.query_devices") as mock_query:
                winner = main.auto_select_mic()
                self.assertEqual(winner, 3)
                mock_query.assert_not_called()


class WhisperKnobsWiringTests(unittest.TestCase):
    """Test beam_size, best_of, and threshold wiring."""

    def test_whisper_config_defaults_preserved(self):
        cfg = CONFIG.get("whisper", {})
        self.assertEqual(cfg.get("beam_size", 1), 1)
        self.assertEqual(cfg.get("best_of", 1), 1)
        self.assertEqual(cfg.get("temperature", 0.0), 0.0)


class HermeticBarrierHardwareGuardTests(unittest.TestCase):
    """Test that unmocked sounddevice hardware access is strictly prevented."""

    def test_unmocked_sounddevice_raises_assertion_error(self):
        import sounddevice as sd
        with self.assertRaises(AssertionError) as ctx:
            sd.InputStream(channels=1)
        self.assertIn("Hermetic test violation", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
