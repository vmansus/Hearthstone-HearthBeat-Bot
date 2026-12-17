"""Locate the actual concession label before clicking a background menu."""
import re
import time
import os
from pathlib import Path

import cv2
from src.capture.box_window_capture import WindowFrames, read_client_pixels
from src.window_geometry import WindowUnavailable


def concession_point(evidence, offset=(0, 0), scale=1):
    targets = []
    for line in evidence.lines:
        label = re.sub(r'[\s。.!！]', '', line.text).casefold()
        if label not in ('认输', '投降', 'concede') or line.confidence < .90 or not line.box:
            continue
        xs, ys = zip(*line.box)
        targets.append((round((min(xs)+max(xs))/2/scale + offset[0]),
                        round((min(ys)+max(ys))/2/scale + offset[1])))
    return targets[0] if len(targets) == 1 else None


class ConcedeUi:
    def __init__(self, backend, frames=None, sleep=time.sleep):
        self.backend = backend
        self.frames = frames or WindowFrames()
        self.sleep = sleep
        self.opened = False
        self.opened_geometry = None
        self.last_menu_labels = ()

    def find(self, hwnd):
        geometry, pixels = read_client_pixels(self.frames, hwnd)
        width, height = geometry.size
        left, top = round(width*.24), round(height*.10)
        crop = pixels[top:round(height*.88), left:round(width*.76), :3]
        evidence = self.backend.recognize(cv2.resize(crop, None, fx=2, fy=2),
                                          'concede-menu', 'concede-label')
        self.last_menu_labels = tuple(re.sub(r'\s+', '', line.text).casefold() for line in evidence.lines)
        if self.opened:
            directory = Path(os.environ.get('LOCALAPPDATA', '.'))/'EmberArk'/'diagnostics'
            try:
                directory.mkdir(parents=True,exist_ok=True)
                cv2.imwrite(str(directory/'concede-menu.png'),pixels)
            except OSError:
                pass
        return geometry, concession_point(evidence, (left, top), 2)

    def submit(self, hwnd, click_point, cancel, *, allow_open=True):
        geometry, point = self.find(hwnd)
        if self.opened and self.opened_geometry != geometry:
            self.opened = False
            self.opened_geometry = None
        if point is None and not allow_open:
            return False
        if point is None and not self.opened:
            cancel()
            width, height = geometry.size
            click_point(round(width*.979), round(height*.978))
            self.opened = True
            self.opened_geometry = geometry
        for _ in range(4):
            if point is not None:
                click_point(*point)
                self.opened = False
                return True
            self.sleep(.15)
            current, point = self.find(hwnd)
            if current != geometry:
                self.opened = False
                self.opened_geometry = None
                raise WindowUnavailable('投降菜单检测期间窗口尺寸发生变化，未点击')
        return False

    def dismiss(self, hwnd, click_point):
        if not self.opened:
            return
        geometry, point = self.find(hwnd)
        known_menu = point is not None or any(label in ('选项','options','退出游戏','返回游戏') for label in self.last_menu_labels)
        if known_menu:
            width,height = geometry.size
            click_point(round(width*.979),round(height*.978))
        self.opened = False

    def close(self):
        self.frames.close()


class NativeConcedeUi:
    """Use the current client's own menu; no coordinates or OCR."""
    def __init__(self, step, sleep=time.sleep):
        self.step=step;self.sleep=sleep;self.opened=False

    def submit(self, hwnd, click_point, cancel, *, allow_open=True):
        cancelled=False
        for attempt in range(4):
            result=self.step('submit' if allow_open else 'existing_only')
            self.opened=bool(result.get('menu_opened') or result.get('menu_shown'))
            if result.get('game_over'):return False
            if result.get('reason') in ('unsupported_context','unrelated_dialog'):return False
            if result.get('requested') or result.get('confirmation_submitted'):return True
            if (not self.opened and result.get('reason') == 'menu_button_unavailable'
                    and not result.get('handled')):
                return None
            if result.get('reason')=='cancel_selection_required':
                if not allow_open or cancelled or not callable(cancel):return False
                cancel();cancelled=True
            # A menu click can create a warning; finish only that owned warning
            # before reporting submission to the outer receipt observer.
            if attempt<3:self.sleep(.1)
        return False

    def dismiss(self, hwnd, click_point):
        self.step('dismiss');self.opened=False

    def close(self):
        pass
