import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.card_compatibility import URL, CardCoverage, refresh, rows, simple_minion

OWL = {
    "id": "CS3_037",
    "dbfId": 72248,
    "type": "MINION",
    "name": "翡翠天爪枭",
    "cost": 1,
    "attack": 2,
    "health": 1,
    "cardClass": "NEUTRAL",
    "collectible": True,
    "race": "BEAST",
    "races": ["ELEMENTAL", "BEAST"],
    "mechanics": ["RUSH"],
    "text": "<b>突袭</b>",
}


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "cards.json"
        self.path.write_text(
            json.dumps(
                [
                    OWL,
                    {"id": "GAME_005", "dbfId": 1, "name": "coin"},
                    {"id": "HERO_06", "dbfId": 274, "name": "hero"},
                ]
            ),
            encoding="utf8",
        )
        self.base = rows(self.path.read_bytes())
        self.coverage = CardCoverage(MagicMock(), self.root, self.root, update=False)

    def test_basic_minion_whitelist(self):
        self.assertEqual(simple_minion(OWL)["races"], ["BEAST", "ELEMENTAL"])
        for props in (
            {"text": "突袭。战吼：抽牌"},
            {"mechanics": ["BATTLECRY"]},
            {"type": "SPELL"},
            {"collectible": False},
            {"text": ""},
            {"overload": 1},
        ):
            self.assertIsNone(simple_minion(dict(OWL, **props)))

    @patch("urllib.request.urlopen")
    def test_refresh_is_atomic_and_does_not_change_running_game(self, fetch):
        path = self.coverage.data / "cards.zhCN.json"
        response = fetch.return_value.__enter__.return_value
        response.url = URL
        data = list(self.base.values()) + [dict(OWL, id="NEW", dbfId=100000)]
        response.read.return_value = json.dumps(data).encode()
        refresh(path, self.base)
        self.assertNotIn("NEW", self.coverage.cards)
        self.assertIn(
            "NEW", CardCoverage(MagicMock(), self.root, self.root, update=False).cards
        )
        refresh(path, self.base)
        fetch.assert_called_once()
        before = path.read_bytes()
        for invalid in [
            b"[]",
            b"broken",
            json.dumps([dict(OWL, dbfId=0), *data[1:]]).encode(),
        ]:
            response.read.return_value = invalid
            with self.assertLogs("src.card_compatibility", level="WARNING"):
                refresh(path, self.base, True)
            self.assertEqual(path.read_bytes(), before)

    def test_unrecognised_choice_keeps_entity_and_no_repeat_lookup(self):
        c = self.coverage
        c.engine.request.return_value = {
            "coverage": [
                {
                    "id": "ABC",
                    "native": False,
                    "supported": False,
                    "known": False,
                    "extra": False,
                }
            ]
        }
        req = {"offers": [{"card": "ABC", "id": "1"}, {"card": "ABC", "id": "2"}]}
        for _ in range(2):
            missing = c.inspect(req)
            self.assertEqual(c.fallback(req, missing)["selected"], ["1"])
        self.assertEqual(len(c.report["fallbacks"]), 1)
        c.engine.request.assert_called_once()

    def test_omit_only_unknown_hand_and_its_targets(self):
        hand = [{"id": "5", "card": "BAD"}, {"id": "6", "card": "OK"}]
        end = {"kind": "end", "source": "", "target": "", "choose": ""}
        play = {"kind": "play", "source": "6", "target": "", "choose": ""}
        req = {
            "hand": hand,
            "allowed": [end, play, dict(play, target="5"), dict(play, source="5")],
        }
        self.assertEqual(
            self.coverage.reduced_hand(req, {"BAD"})["allowed"], [end, play]
        )
        self.assertEqual(len(req["hand"]), 2)
        req["enemy"] = {"board": [{"card": "BAD"}]}
        self.assertIsNone(self.coverage.reduced_hand(req, {"BAD"}))
        self.assertEqual(self.coverage.fallback(req, {"BAD"}), play)
        req["allowed"] = [end]
        self.assertEqual(self.coverage.fallback(req, {"BAD"}), end)
        req["allowed"] = []
        from src.box_component_data import BoxDataUnavailable
        with self.assertRaises(BoxDataUnavailable):
            self.coverage.fallback(req, {"BAD"})
