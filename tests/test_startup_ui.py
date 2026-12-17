import unittest
from src.startup_ui import startup_point

class StartupUiTests(unittest.TestCase):
    def snapshot(self):return dict(scene='LOGIN',ready=True,width=1302,height=678,instance=1,controls=[dict(name='FullscreenClickCatcher',point=dict(x=651,y=360,z=512)),dict(name='Icon',point=dict(x=250,y=595,z=510))])
    def test_actual_click_catcher_is_selected_without_clicking_ratings_link(self):
        self.assertEqual(startup_point(self.snapshot()),(651,360))
    def test_no_input_in_gameplay_or_hidden_rating_screen(self):
        s=self.snapshot();s['scene']='GAMEPLAY';self.assertIsNone(startup_point(s))
        s=self.snapshot();s['ready']=False;self.assertIsNone(startup_point(s))
    def test_ambiguous_control_is_not_guessed(self):
        s=self.snapshot();s['controls'].append(s['controls'][0]);self.assertIsNone(startup_point(s))
    def test_offscreen_or_unprojected_control_is_not_clicked(self):
        for point in (dict(x=1500,y=360,z=1),dict(x=651,y=360,z=0)):
            s=self.snapshot();s['controls'][0]['point']=point;self.assertIsNone(startup_point(s))
