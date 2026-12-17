import os
import unittest
from unittest.mock import Mock,patch

import desktop_app
import web_ui


class RecommendationSourceTests(unittest.TestCase):
    def test_gui_persists_both_sources_without_changing_active_run(self):
        config=dict(web_ui.DEFAULT_CONFIG,daily_schedule_enabled=False,
                    recommendation_source='component')
        with patch('web_ui.load_config',side_effect=lambda:dict(config)), \
                patch('web_ui.save_config',side_effect=lambda value:config.update(value)):
            app=desktop_app.DesktopApp()
            app.root.withdraw()
            try:
                app.game_exe.set('')
                app.launcher_exe.set('')
                app.active_source='component'
                app.process=Mock()
                self.assertEqual(app.recommendation_source.get(),'盒子通讯直读')
                app.recommendation_source.set('OCR 识别')
                self.assertTrue(app._save())
                self.assertEqual(config['recommendation_source'],'ocr')
                self.assertEqual(app.active_source,'component')
                app.recommendation_source.set('盒子通讯直读')
                self.assertTrue(app._save())
                self.assertEqual(config['recommendation_source'],'component')
            finally:app.root.destroy()

    def test_ocr_worker_does_not_start_collector_or_inherit_direct_mode(self):
        with patch.dict(os.environ,{'HS_SELECTED_RECOMMENDATION_SOURCE':'ocr',
                                    'HS_RECOMMENDATION_SOURCE':'component',
                                    'HS_BOX_COMPONENT_PACKET':'old'}), \
                patch('get_screen.bind_game_client',return_value=Mock(pid=12,executable='game')), \
                patch('web_ui.load_config',return_value={'recommendation_source':'component'}), \
                patch('web_ui._apply_constants'),patch('main.run_foreground',return_value=None) as run, \
                patch('desktop_app.subprocess.Popen') as spawn:
            self.assertEqual(desktop_app._bot_process('native',12,r'C:\Games\Hearthstone.exe','deck'),0)
            run.return_value=3
            self.assertEqual(desktop_app._bot_process('native',12,r'C:\Games\Hearthstone.exe','deck'),3)
            self.assertNotIn('HS_RECOMMENDATION_SOURCE',os.environ)
            self.assertNotIn('HS_BOX_COMPONENT_PACKET',os.environ)
            spawn.assert_not_called()
