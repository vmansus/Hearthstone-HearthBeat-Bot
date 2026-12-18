"""Select a named deck on the bound client's chooser without moving the OS mouse."""

from dataclasses import dataclass
from pathlib import Path
import time

import cv2

from src.capture.box_window_capture import WindowFrames, read_client_pixels
from src.deck_catalog import first_named_deck, normalize_deck_name, read_decks


CONTENT_RATIO = 1.351  # Hearthstone-Script GameRationConst
COLS = (-0.32975, -0.16005, 0.00955)
ROWS = (-0.24005, -0.0317, 0.1766)


@dataclass(frozen=True)
class DeckSelection:
    name: str
    deck_id: str
    page: int
    slot: int


class DeckSelectionPending(RuntimeError):
    """The picker is not yet safe to click; matchmaking must wait."""


class LiveDeckSelector:
    def __init__(self, reader, click_module=None, geometry_reader=None,
                 sleep=time.sleep):
        import click
        from get_screen import get_HS_hwnd
        from src.window_geometry import read_window_geometry
        self.reader = reader
        self.click = click_module or click
        self.geometry_reader = geometry_reader or (lambda: read_window_geometry(get_HS_hwnd()))
        self.sleep = sleep

    def _snapshot(self):
        value = self.reader.execute()
        if not value.get('ready') or value.get('scene') != 'TOURNAMENT':
            raise DeckSelectionPending('等待客户端卡组选择界面')
        return value

    def _press(self, snapshot, point):
        geometry = self.geometry_reader()
        if (snapshot.get('width'), snapshot.get('height')) != geometry.size:
            raise DeckSelectionPending('选卡组时窗口尺寸变化，重新读取')
        if not point or point.get('z', 0) <= 0:
            raise DeckSelectionPending('卡组控件坐标尚未就绪')
        x, y = round(point['x']), round(point['y'])
        if not (0 <= x < geometry.size[0] and 0 <= y < geometry.size[1]):
            raise DeckSelectionPending('卡组控件尚未进入窗口')
        with self.click.hearthstone_action_session(geometry):
            self.click.click_client_point(x, y)

    def select(self, name, log_root=None):
        first = self._snapshot()
        # Actual client order supports newly created decks and duplicate names.
        target = next((d for d in first.get('decks', []) if
                       normalize_deck_name(d.get('name')) == normalize_deck_name(name)), None)
        if target is None:
            raise DeckSelectionPending(f'客户端卡组列表中找不到：{name}')
        target_id = str(target['deck_id'])
        visited = set()
        for _ in range(first.get('page_count', 0) + 2):
            current = self._snapshot()
            deck = next((d for d in current.get('decks', []) if str(d['deck_id']) == target_id), None)
            if deck is None:
                raise DeckSelectionPending('卡组列表已更新，重新选择')
            if str(current.get('selected_id')) == target_id:
                return DeckSelection(deck['name'], target_id, deck['page'], deck['slot'])
            page = current['current_page']
            if page == deck['page']:
                if not deck.get('active') or not deck.get('selectable'):
                    raise DeckSelectionPending('目标卡组尚不可选择')
                self._press(current, deck.get('point'))
                # Selection must be acknowledged by the client, never just by RPC.
                for _ in range(12):
                    self.sleep(.1)
                    if str(self._snapshot().get('selected_id')) == target_id:
                        return DeckSelection(deck['name'], target_id, deck['page'], deck['slot'])
                raise DeckSelectionPending('卡组点击尚未得到客户端确认')
            if page in visited:
                raise DeckSelectionPending('卡组页面尚未切换')
            visited.add(page)
            self._press(current, current.get('next' if page < deck['page'] else 'previous'))
            for _ in range(12):
                self.sleep(.1)
                if self._snapshot()['current_page'] != page:
                    break
        raise DeckSelectionPending('等待卡组页面就绪')


_live_selector = None


def select_bound_deck(name, log_root, backend):
    global _live_selector
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    from src.client_session_tools import ClientSessionTools
    client = get_bound_client()
    if client is not None and not client.is_alive():
        raise DeckSelectionPending('绑定的炉石客户端已变化')
    pid = client.pid if client is not None else 0
    if pid:
        if _live_selector is None or _live_selector.reader.pid != pid:
            _live_selector = LiveDeckSelector(ClientSessionTools(pid, client.executable,
                data_root()/'ui/EmberArk.SessionTools.v31.dll', operation='deck_picker'))
        return _live_selector.select(name, log_root)
    return DeckSelector(backend).select(name, log_root)


def tile_centers(width, height):
    usable = height * CONTENT_RATIO
    return tuple((round(width / 2 + col * usable),
                  round(height / 2 + row * height))
                 for row in ROWS for col in COLS)


def expected_pages(decks):
    displayed = list(reversed(decks))
    return [displayed[index:index + 9]
            for index in range(0, len(displayed), 9)]


def identify_page(names, pages):
    scores = []
    for index, page in enumerate(pages):
        score = sum(normalize_deck_name(names[slot]) ==
                    normalize_deck_name(deck.name)
                    for slot, deck in enumerate(page) if names[slot])
        scores.append((score, index))
    if not scores:
        return None
    best_score, best_index = max(scores)
    required = min(3, len(pages[best_index]))
    tied = sum(score == best_score for score, _ in scores) > 1
    return best_index if best_score >= required and not tied else None


class DeckSelector:
    def __init__(self, backend, capture_factory=WindowFrames,
                 sleep=time.sleep):
        self.backend = backend
        self.capture_factory = capture_factory
        self.sleep = sleep

    def scan_names(self, pixels):
        height, width = pixels.shape[:2]
        centers = tile_centers(width, height)
        left = max(0, centers[0][0] - round(height * 0.12))
        right = min(width, centers[2][0] + round(height * 0.12))
        top = max(0, centers[0][1] - round(height * 0.075))
        bottom = min(height, centers[6][1] + round(height * 0.075))
        crop = cv2.resize(pixels[top:bottom, left:right, :3], None,
                          fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        evidence = self.backend.recognize(crop, "deck_chooser", "deck_names")
        names = [""] * 9
        confidence = [0.0] * 9
        for line in evidence.lines:
            if line.confidence < 0.80 or not line.text.strip():
                continue
            x = left + sum(point[0] for point in line.box) / 8
            y = top + sum(point[1] for point in line.box) / 8
            nearest = min(range(9), key=lambda slot:
                          (x - centers[slot][0]) ** 2 +
                          (y - centers[slot][1]) ** 2)
            if (abs(x - centers[nearest][0]) <= height * 0.12
                    and abs(y - centers[nearest][1]) <= height * 0.055
                    and line.confidence > confidence[nearest]):
                names[nearest] = line.text.strip()
                confidence[nearest] = line.confidence
        return tuple(names)

    def selected_name(self, pixels):
        height, width = pixels.shape[:2]
        usable = height * CONTENT_RATIO
        x = round(width / 2 + usable * 0.30)
        y = round(height / 2 + height * 0.14)
        crop = pixels[max(0, y - round(height * 0.038)):
                      min(height, y + round(height * 0.045)),
                      max(0, x - round(height * 0.14)):
                      min(width, x + round(height * 0.14)), :3]
        enlarged = cv2.resize(crop, None, fx=3, fy=3,
                               interpolation=cv2.INTER_CUBIC)
        evidence = self.backend.recognize(enlarged, "selected_deck", "selected_name")
        return tuple(line.text for line in evidence.lines
                     if line.confidence >= 0.85)

    @staticmethod
    def _page_arrow(width, height, direction):
        usable = height * CONTENT_RATIO
        x_ratio = -0.4614 if direction < 0 else 0.116
        return (round(width / 2 + x_ratio * usable),
                round(height / 2 - 0.016 * height))

    def select(self, name, log_root):
        import click
        from get_screen import get_HS_hwnd

        decks = read_decks(Path(log_root))
        target = first_named_deck(decks, name)
        if target is None:
            raise ValueError(f"Decks.log 中找不到卡组：{name}")
        pages = expected_pages(decks)
        target_index = list(reversed(decks)).index(target)
        target_page, target_slot = divmod(target_index, 9)
        frames = self.capture_factory()
        try:
            for _ in range(len(pages) + 2):
                hwnd = get_HS_hwnd()
                geometry, pixels = read_client_pixels(frames, hwnd)
                names = self.scan_names(pixels)
                current_page = identify_page(names, pages)
                if current_page is None:
                    raise RuntimeError(f"无法核对卡组页面：{names}")
                if current_page == target_page:
                    if (normalize_deck_name(names[target_slot])
                            != normalize_deck_name(target.name)):
                        raise RuntimeError("目标卡组位置与画面名称不符")
                    x, y = tile_centers(*geometry.size)[target_slot]
                    with click.hearthstone_action_session(geometry):
                        click.click_client_point(x, y)
                    self.sleep(0.5)
                    _, selected_pixels = read_client_pixels(frames, hwnd)
                    if normalize_deck_name(target.name) not in {
                            normalize_deck_name(item)
                            for item in self.selected_name(selected_pixels)}:
                        raise RuntimeError("点击后未看到目标卡组名称")
                    return DeckSelection(target.name, target.deck_id,
                                         target_page, target_slot)
                direction = 1 if current_page < target_page else -1
                x, y = self._page_arrow(*geometry.size, direction)
                with click.hearthstone_action_session(geometry):
                    click.click_client_point(x, y)
                self.sleep(0.5)
            raise RuntimeError("切换卡组页面次数超限")
        finally:
            frames.close()


def match_bound_queue():
    """Start only the configured mode and positively selected deck."""
    from src.queue_mode import effective_queue_mode,QUEUE_SPECS
    mode=effective_queue_mode()
    if mode not in QUEUE_SPECS:return False
    ranked,visuals,_,start_operation=QUEUE_SPECS[mode]
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    from src.client_session_tools import ClientSessionTools
    client=get_bound_client()
    if client is None:return False
    if not client.is_alive():raise DeckSelectionPending('绑定的客户端已变化')
    from src.rank_hold import prepare_queue,RankHoldPending,RankHoldBlocked
    try:hold=prepare_queue(client,mode)
    except RankHoldPending as exc:raise DeckSelectionPending(str(exc)) from exc
    except RankHoldBlocked as exc:
        import FSM_action
        FSM_action.info_print(str(exc));FSM_action.request_stop_after_game()
        raise DeckSelectionPending(str(exc)) from exc
    if hold is not None and hold.action=='concede':print('段位保持：'+hold.reason+'；进入下一局后优先投降。',flush=True)
    reader=ClientSessionTools(client.pid,client.executable,
        data_root()/'ui/EmberArk.SessionTools.v31.dll',operation='deck_picker')
    try:
        selector=LiveDeckSelector(reader)
        current=selector._snapshot();play=current.get('play') or {}
        if current.get('ranked') is not ranked or current.get('visuals')!=visuals:
            raise DeckSelectionPending('开始按钮前尚未确认配置的对战模式')
        if not current.get('selected_id') or play.get('enabled') is not True:
            raise DeckSelectionPending('开始按钮尚不可用')
        starter=ClientSessionTools(client.pid,client.executable,
            data_root()/'ui/EmberArk.SessionTools.v31.dll',operation=start_operation,argument=str(current['selected_id']))
        try:
            if starter.execute().get('handled') is not True:
                raise DeckSelectionPending('客户端尚未接受匹配开始操作')
        finally:starter.close()
        return True
    finally:reader.close()
