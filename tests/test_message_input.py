import json
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import main
from src.message_input import MessageClient, MessageError, PROTOCOL


RECOMMENDATION = "打法参考A\n打出5号位随从\n放置于我方7号位"


class MessageInputTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.inbox = self.root / "requests"
        self.outbox = self.root / "responses"
        self.inbox.mkdir()
        self.outbox.mkdir()
        self.client = MessageClient(self.root, timeout=2)
        self.state = {
            "protocol": PROTOCOL,
            "client": "solostone",
            "offline": True,
            "session_id": "session-1",
            "match_id": "local-match-1",
            "phase": "player_turn",
            "turn": 2,
            "revision": 9,
        }
        self.write_status()

    def write_status(self):
        (self.root / "status.json").write_text(json.dumps(self.state), encoding="utf-8")

    def receive(self, **changes):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            request_file = next(self.inbox.glob("*.json"), None)
            if request_file:
                request = json.loads(request_file.read_text(encoding="utf-8"))
                request_file.unlink()
                response = {
                    "protocol": PROTOCOL,
                    "request_id": request["request_id"],
                    "session_id": request["session_id"],
                    "accepted": True,
                    **changes,
                }
                draft = self.outbox / f"{request_file.stem}.tmp"
                draft.write_text(json.dumps(response), encoding="utf-8")
                draft.replace(self.outbox / request_file.name)
                return request
            time.sleep(0.01)
        raise AssertionError("test receiver did not receive a message")

    def test_recommendation_uses_position_and_snapshot_without_pixels(self):
        observed = self.client.status()
        with ThreadPoolExecutor(max_workers=1) as pool:
            receiver = pool.submit(self.receive)
            result = self.client.apply_recommendation(
                RECOMMENDATION, observed_status=observed)
            request = receiver.result()
        self.assertTrue(result["accepted"])
        self.assertEqual(request["expected_revision"], 9)
        self.assertEqual(request["match_id"], "local-match-1")
        self.assertEqual(request["type"], "action")
        self.assertEqual(request["action"]["source"],
                         {"kind": "hand_slot", "owner": "friendly", "index": 5})
        self.assertEqual(request["action"]["destination"],
                         {"kind": "board_slot", "owner": "friendly", "index": 7})

    def test_recommendation_rejects_changed_snapshot_before_publishing(self):
        observed = self.client.status()
        changes = {"session_id": "session-2", "match_id": "local-match-2",
                   "turn": 3, "revision": 10}
        for field, value in changes.items():
            with self.subTest(field=field):
                self.state = {**observed, field: value}
                self.write_status()
                with self.assertRaisesRegex(MessageError, "局面已变化"):
                    self.client.apply_recommendation(
                        RECOMMENDATION, observed_status=observed)
                self.assertFalse(list(self.inbox.iterdir()))

    def test_next_game_requires_settlement(self):
        with self.assertRaisesRegex(MessageError, "尚未结算"):
            self.client.next_game()
        self.assertFalse(list(self.inbox.iterdir()))

        self.state["phase"] = "finished"
        self.write_status()
        with ThreadPoolExecutor(max_workers=1) as pool:
            receiver = pool.submit(self.receive, match_id="local-match-2")
            result = self.client.next_game()
            request = receiver.result()
        self.assertEqual(request["type"], "next_game")
        self.assertEqual(result["match_id"], "local-match-2")

    def test_requires_offline_receiver_and_correct_phase(self):
        self.state["offline"] = False
        self.write_status()
        with self.assertRaisesRegex(MessageError, "离线协议"):
            self.client.apply_recommendation(RECOMMENDATION)
        self.state.update(offline=True, phase="opponent_turn")
        self.write_status()
        with self.assertRaisesRegex(MessageError, "不匹配"):
            self.client.apply_recommendation(RECOMMENDATION)
        self.assertFalse(list(self.inbox.iterdir()))

    def test_rejects_response_for_another_session(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            receiver = pool.submit(self.receive, session_id="wrong-session")
            with self.assertRaisesRegex(MessageError, "回执与本次请求不匹配"):
                self.client.apply_recommendation(RECOMMENDATION)
            receiver.result()

    def test_receiver_refusal_stays_a_failure(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            receiver = pool.submit(self.receive, accepted=False, error="revision_changed")
            with self.assertRaisesRegex(MessageError, "revision_changed"):
                self.client.apply_recommendation(RECOMMENDATION)
            receiver.result()

    def test_timeout_discards_unclaimed_request(self):
        client = MessageClient(self.root, timeout=0.05)
        with self.assertRaisesRegex(MessageError, "执行状态未知"):
            client.apply_recommendation(RECOMMENDATION)
        self.assertFalse(list(self.inbox.iterdir()))

    def test_message_entry_runs_with_foreground_dependencies_blocked(self):
        output = StringIO()
        modules = {"FSM_action": None, "keyboard": None, "click": None, "pynput": None}
        with patch.dict(sys.modules, modules), redirect_stdout(output):
            result = main.main(["message", "--root", str(self.root), "status"])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue())["client"], "solostone")

        output = StringIO()
        with patch("main.run_foreground") as foreground, redirect_stderr(output):
            result = main.main(["--message"])
        self.assertEqual(result, 2)
        foreground.assert_not_called()
