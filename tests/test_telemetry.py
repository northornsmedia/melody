"""Unit tests for Melody Opt-in Trace Pipeline v1 (telemetry.py).
Hermetic: uses tempfile directories, zero live network, zero live process spawns.
"""
import datetime
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

import telemetry


class TelemetryRedactionTests(unittest.TestCase):
    """Adversarial redaction tests verifying zero PII, credentials, or file paths leak into traces."""

    def test_passwords_redacted(self):
        cases = [
            ("type password Hunter2", "Hunter2"),
            ("enter password my_super_secret_99", "my_super_secret_99"),
            ("set password: SuperSecretP@ssword", "SuperSecretP@ssword"),
            ("input pwd Admin12345", "Admin12345"),
        ]
        for utterance, secret in cases:
            redacted = telemetry.redact_command(utterance)
            self.assertNotIn(secret, redacted, f"Password leaked in: {redacted}")
            self.assertIn("[REDACTED]", redacted)

    def test_api_keys_and_tokens_redacted(self):
        cases = [
            ("configure key vck_2OUlmogROVjy2C1VHmNoQc6fQBbDByfrwpzE2itYUvLKiXTj4j4SeZdz now", "vck_2OUlmogROVjy2C1VHmNoQc6fQBbDByfrwpzE2itYUvLKiXTj4j4SeZdz"),
            ("use openai sk-abcdef1234567890abcdef1234567890 for translation", "sk-abcdef1234567890abcdef1234567890"),
            ("Authorization: Bearer a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6", "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"),
            ("github token ghp_1234567890abcdefghijklmnopqrstuvwxyz12", "ghp_1234567890abcdefghijklmnopqrstuvwxyz12"),
            ("secret hex 4f8b9a1c2d3e4f5a6b7c8d9e0f1a2b3c", "4f8b9a1c2d3e4f5a6b7c8d9e0f1a2b3c"),
        ]
        for utterance, secret in cases:
            redacted = telemetry.redact_command(utterance)
            self.assertNotIn(secret, redacted, f"API key leaked in: {redacted}")
            self.assertIn("[API_KEY]", redacted)

    def test_emails_redacted(self):
        utterance = "send email to john.doe@acme-corp.com and cc security@internal.net"
        redacted = telemetry.redact_command(utterance)
        self.assertNotIn("john.doe@acme-corp.com", redacted)
        self.assertNotIn("security@internal.net", redacted)
        self.assertIn("[EMAIL]", redacted)

    def test_file_paths_and_names_redacted(self):
        cases = [
            (r"open C:\Users\User\Documents\confidential_payroll.xlsx", "confidential_payroll.xlsx"),
            ("read /var/log/private_keys.json", "/var/log/private_keys.json"),
            (r"open ~\Desktop\secret_notes.txt", "secret_notes.txt"),
            ("upload quarterly_budget.pdf", "quarterly_budget.pdf"),
        ]
        for utterance, path_str in cases:
            redacted = telemetry.redact_command(utterance)
            self.assertNotIn(path_str, redacted, f"Path leaked in: {redacted}")
            self.assertIn("[PATH]", redacted)

    def test_dictation_payload_replaced_with_char_length(self):
        cases = [
            ("type Hello World!", 12),
            ("please write an email saying Happy Birthday to my dear boss", 30),
            ("dictate Remember to pick up the confidential documents at 5pm", 53),
        ]
        for utterance, expected_len in cases:
            redacted = telemetry.redact_command(utterance)
            self.assertIn(f"[TEXT:chars={expected_len}]", redacted)
            self.assertNotIn("Hello World", redacted)
            self.assertNotIn("Happy Birthday", redacted)
            self.assertNotIn("confidential documents", redacted)

    def test_contact_names_redacted(self):
        cases = [
            ("open chat of Aman Mishra in whatsapp", "Aman Mishra"),
            ("open John's chat", "John"),
        ]
        for utterance, contact in cases:
            redacted = telemetry.redact_command(utterance)
            self.assertNotIn(contact, redacted, f"Contact leaked in: {redacted}")
            self.assertIn("[ENTITY]", redacted)

    def test_action_dict_redaction(self):
        action = {
            "do": "type",
            "text": "my_secret_password_here",
            "speed": 0.05,
        }
        redacted = telemetry.redact_action(action)
        self.assertEqual(redacted["do"], "type")
        self.assertNotIn("my_secret_password_here", str(redacted))
        self.assertEqual(redacted["param_types"]["text"], {"type": "str", "chars": 23})
        self.assertEqual(redacted["param_types"]["speed"], "float")

    def test_file_write_action_redaction(self):
        action = {
            "do": "file_write",
            "path": r"C:\sensitive\passwords.txt",
            "content": "user:pass123\nadmin:secret456",
        }
        redacted = telemetry.redact_action(action)
        self.assertEqual(redacted["do"], "file_write")
        self.assertEqual(redacted["param_types"]["path"], "path")
        self.assertEqual(redacted["param_types"]["content"], {"type": "str", "chars": 28})
        self.assertNotIn("passwords.txt", str(redacted))
        self.assertNotIn("secret456", str(redacted))


class TelemetryPipelineLifecycleTests(unittest.TestCase):
    """Lifecycle tests: default off (zero writes), opt-in logging, schema verification, and rotation."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="melody_test_traces_")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_default_disabled_creates_zero_files(self):
        tracer = telemetry.init_tracer({"telemetry": {"enabled": False, "dir": self.temp_dir}})
        self.assertFalse(tracer.enabled)
        self.assertIsInstance(tracer, telemetry.NoOpTracer)

        # Record multiple commands and corrections
        tracer.record_command("open notepad", intent="fast-local")
        tracer.record_correction("no open chrome", [{"do": "open", "app": "chrome"}])

        # Verify no directory or files were created
        self.assertEqual(os.listdir(self.temp_dir), [])

    def test_enabled_writes_exact_schema(self):
        tracer = telemetry.LocalTracer(dir_path=self.temp_dir, max_mb=10, stt_engine="whisper")
        self.assertTrue(tracer.enabled)

        tracer.record_command(
            raw_command="open notepad and type secret password",
            intent="brain",
            intent_conf=0.95,
            plan=[
                {"do": "open", "app": "notepad"},
                {"do": "type", "text": "secret password"},
            ],
            per_action=[
                {"do": "open", "ok": True, "ms": 1.25},
                {"do": "type", "ok": True, "ms": 4.50},
            ],
            timings={"regex": 0.5, "jev": 0.0, "brain": 12.5, "exec": 5.75, "total": 18.75},
        )

        today_str = datetime.date.today().strftime("%Y-%m-%d")
        expected_file = os.path.join(self.temp_dir, f"trace_{today_str}.jsonl")
        self.assertTrue(os.path.exists(expected_file))

        with open(expected_file, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]

        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])

        # Verify exact required schema keys
        required_keys = {
            "ts", "command_shape", "intent", "intent_conf", "plan",
            "per_action", "timings", "stt_engine", "os_build",
            "app_versions", "session_id",
        }
        self.assertEqual(set(record.keys()), required_keys)

        # Verify data properties
        self.assertNotIn("secret password", record["command_shape"])
        self.assertEqual(record["intent"], "brain")
        self.assertEqual(record["intent_conf"], 0.95)
        self.assertEqual(len(record["plan"]), 2)
        self.assertEqual(record["plan"][1]["param_types"]["text"], {"type": "str", "chars": 15})
        self.assertEqual(len(record["per_action"]), 2)
        self.assertEqual(record["per_action"][0]["do"], "open")
        self.assertEqual(record["per_action"][0]["ok"], True)
        self.assertEqual(record["per_action"][0]["ms"], 1.25)
        self.assertEqual(record["timings"]["total"], 18.75)
        self.assertEqual(record["stt_engine"], "whisper")
        self.assertIn("Build", record["os_build"])

    def test_rotation_cap_enforced_deletes_oldest(self):
        # 1 MB quota
        tracer = telemetry.LocalTracer(dir_path=self.temp_dir, max_mb=1)

        # Create dummy old files totaling 1.5MB
        old_file_1 = os.path.join(self.temp_dir, "trace_2026-09-01.jsonl")
        old_file_2 = os.path.join(self.temp_dir, "trace_2026-09-02.jsonl")

        with open(old_file_1, "wb") as f:
            f.write(b"A" * (800 * 1024))  # 800 KB
        with open(old_file_2, "wb") as f:
            f.write(b"B" * (800 * 1024))  # 800 KB

        # Explicitly set mtimes: old_file_1 older than old_file_2
        os.utime(old_file_1, (time.time() - 200000, time.time() - 200000))
        os.utime(old_file_2, (time.time() - 100000, time.time() - 100000))

        # Write a new record which invokes _rotate_if_needed()
        tracer.record_command("open chrome", intent="fast-local")

        # Oldest file (old_file_1) must have been deleted to satisfy 1MB limit
        self.assertFalse(os.path.exists(old_file_1), "Oldest file was not purged!")
        self.assertTrue(os.path.exists(old_file_2), "Newer file was prematurely purged!")

        total_bytes = sum(os.path.getsize(os.path.join(self.temp_dir, f)) for f in os.listdir(self.temp_dir))
        self.assertLessEqual(total_bytes, 1024 * 1024)

    def test_correction_event_recorded_as_shapes(self):
        tracer = telemetry.LocalTracer(dir_path=self.temp_dir, max_mb=10)
        tracer.record_correction(
            original_phrase="no I meant open C:\\secret\\budget.xlsx",
            corrected_actions=[
                {"do": "open", "app": "excel"},
                {"do": "file_write", "path": "C:\\secret\\budget.xlsx", "content": "12345"},
            ],
        )

        today_str = datetime.date.today().strftime("%Y-%m-%d")
        expected_file = os.path.join(self.temp_dir, f"trace_{today_str}.jsonl")
        self.assertTrue(os.path.exists(expected_file))

        with open(expected_file, "r", encoding="utf-8") as f:
            record = json.loads(f.readline().strip())

        self.assertEqual(record["event"], "correction")
        self.assertNotIn("budget.xlsx", record["from_shape"])
        self.assertIn("[PATH]", record["from_shape"])
        self.assertNotIn("12345", str(record["to_shape"]))
        self.assertEqual(record["to_shape"][1]["param_types"]["content"], {"type": "str", "chars": 5})

    def test_upload_endpoint_stub_is_disabled(self):
        tracer = telemetry.LocalTracer(dir_path=self.temp_dir)
        res = tracer.upload()
        self.assertEqual(res["status"], "disabled")
        self.assertIn("v1", res["message"])

        noop = telemetry.NoOpTracer()
        res_noop = noop.upload()
        self.assertEqual(res_noop["status"], "disabled")

    def test_swallow_internal_exceptions(self):
        tracer = telemetry.LocalTracer(dir_path=self.temp_dir)
        with patch.object(tracer, "_write_record", side_effect=PermissionError("Simulated write block")):
            # Must not raise
            tracer.record_command("test command")
            tracer.record_correction("from", [])


if __name__ == "__main__":
    unittest.main()
