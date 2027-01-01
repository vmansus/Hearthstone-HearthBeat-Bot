import unittest
from unittest.mock import patch

import desktop_app
import web_ui


class DecisionUiTests(unittest.TestCase):
    def test_preserve_box_mode_and_running_source(self):
        config = dict(
            web_ui.DEFAULT_CONFIG,
            recommendation_source="ocr",
            daily_schedule_enabled=False,
        )
        with (
            patch("web_ui.load_config", side_effect=lambda: dict(config)),
            patch("web_ui.save_config", side_effect=lambda value: config.update(value)),
        ):
            for index, source in [(1, "hearthmagician"), (0, "ocr")]:
                app = desktop_app.DesktopApp(preview=True)
                try:
                    app.game_exe.set("")
                    app.launcher_exe.set("")
                    app.active_source = "component"
                    self.assertEqual(app.box_mode.get(), "OCR 识别")
                    self.assertEqual(app.source_combo.current(), 1 - index)
                    app.source_combo.current(index)
                    app.source_combo.event_generate("<<ComboboxSelected>>")
                    self.assertTrue(app._save())
                    self.assertEqual(config["recommendation_source"], source)
                    self.assertEqual(config["box_read_mode"], "ocr")
                    self.assertEqual(app.active_source, "component")
                finally:
                    app.root.destroy()
