import unittest
from unittest.mock import Mock

from src.telegram_control import Controller


class RankNotices(unittest.TestCase):
    def setUp(self):
        app = Mock(process=None)
        self.c = Controller(app)
        self.c.bot = Mock(config=dict(owner=1, role=2, name="test", rank=True, result=False))
        self.c.online = True
        self.values = {"wild": Mock(), "standard": Mock()}
        app.statistics_panel.values = self.values
        app.statistics_panel.account_values = {"pass_level": Mock()}
        app.statistics_panel.account_values["pass_level"].get.return_value = "12"
        app.updates.status.get.return_value = ""
        self.send = self.c.bot.enqueue

    def refresh(self, wild, standard):
        self.values["wild"].get.return_value = wild
        self.values["standard"].get.return_value = standard
        self.c.next_tick = 0
        self.c.tick()

    def test_results_stars_positions_and_reload_are_silent(self):
        self.refresh("尚未读取", "尚未读取")
        self.refresh("传说 #232", "钻石 2 · 1/3 星")
        self.c.observe("@event:result:win")
        self.refresh("传说 #198", "钻石 2 · 2/3 星")
        self.refresh("尚未读取", "尚未读取")
        self.refresh("传说 #222", "钻石 2")
        self.send.assert_not_called()

    def test_tiers_merge_once_and_respect_rank_switch(self):
        self.refresh("钻石 1", "黄金 2")
        self.refresh("传说 #12", "黄金 3")
        self.refresh("传说 #12", "黄金 3")
        self.send.assert_called_once_with("notice", ("test · 狂野 · 传说 #12\n标准 · 黄金 3", False))
        self.c.bot.config["rank"] = False
        self.refresh("青铜 10", "黄金 4")
        self.send.assert_called_once()

    def test_result_switch_independent(self):
        self.c.bot.config.update(rank=False, result=True)
        self.c.observe("@event:result:loss")
        self.send.assert_called_once()
