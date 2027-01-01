"""Read-only snapshots of the match being displayed by the Hearthstone client."""

from dataclasses import dataclass
import os
import re
from pathlib import Path
from uuid import uuid4

from log_op import GAME_ENTITY_PATTERN, PLAYER_ID_PATTERN, PLAYER_PATTERN, TAG_CHANGE_PATTERN
from power_log import find_latest_power_log


class MatchSnapshotUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class MatchSnapshot:
    session_id: str
    match_id: str
    turn: int
    revision: int
    phase: str
    origin: str = "hearthstone_power_log"
    option_id: int | None = None


class DisplayedMatchReader:
    def __init__(self, log_root, player_name=None, *, local_player_provider=None):
        self.local_player_provider=local_player_provider
        self.log_root = Path(log_root)
        self.player_name = player_name.strip().casefold() if player_name else None
        self.configured_player_name = self.player_name
        self.file_key = None
        self.offset = 0
        self.session_id = ""
        self._reset_match()

    def _reset_match(self):
        self.match_id = None
        self.revision = 0
        self.names = {}
        self.player_ids = {}
        self.game_entity_id = None
        self.current_player = None
        self.mulligan = {}
        self.step = None
        self.turn = 0
        self.finished = False
        from src.local_branches import BranchTargets
        self.branches = BranchTargets()
        self.option_id = None

    def snapshot(self, *, identity_only=False):
        path = find_latest_power_log(self.log_root)
        if path is None:
            raise MatchSnapshotUnavailable("power_log_missing")
        try:
            with path.open("rb") as stream:
                stat = os.fstat(stream.fileno())
                file_key = (path, stat.st_dev, stat.st_ino)
                if file_key != self.file_key or stat.st_size < self.offset:
                    self.file_key = file_key
                    from src.log_tail import latest_game_offset
                    self.offset = latest_game_offset(path)
                    self.session_id = f"{path.parent.name}:{uuid4().hex}"
                    self._reset_match()
                    self.player_name = self.configured_player_name

                stream.seek(self.offset)
                for raw_line in stream:
                    if not raw_line.endswith(b"\n"):
                        raise MatchSnapshotUnavailable("power_log_update_pending")
                    self.offset += len(raw_line)
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    self._read_line(line)
        except OSError as exc:
            raise MatchSnapshotUnavailable("power_log_unreadable") from exc
        if self.match_id is None:
            raise MatchSnapshotUnavailable("displayed_match_unavailable")

        return MatchSnapshot(self.session_id, self.match_id, self.turn,
                             self.revision, "identity_only" if identity_only else self._phase(), option_id=self.option_id)

    def _read_line(self, line):
        _, is_option, text = line.partition(" GameState.DebugPrintOptions() - ")
        if is_option:
            self.branches.read(text)
            self.option_id = self.branches.packet
            return
        _, separator, payload = line.partition(" GameState.DebugPrintGame() - ")
        if separator:
            if match := PLAYER_ID_PATTERN.fullmatch(payload.strip()):
                player, name = match.groups()
                self.names[player] = name.strip().casefold()
                known=[value for value in self.names.values() if value and not value.startswith('unknown ')]
                if not self.player_name and len(self.names)==2 and len(known)==1:
                    self.player_name=known[0]
            return

        _, separator, payload = line.partition(" GameState.DebugPrintPower() - ")
        if separator:
            if payload.strip() == "CREATE_GAME":
                self._reset_match()
                self.player_name=self.configured_player_name
            elif match := GAME_ENTITY_PATTERN.fullmatch(payload.rstrip()):
                self.game_entity_id = match[1]
            elif match := PLAYER_PATTERN.fullmatch(payload):
                entity, player = match.groups()
                self.player_ids[entity] = player
            return

        _, separator, payload = line.partition(" PowerTaskList.DebugPrintPower() - ")
        if not separator:
            return
        if payload.strip() == "CREATE_GAME":
            self.match_id = str(self.offset)
        if self.match_id is None:
            return
        self.revision = self.offset
        if match := TAG_CHANGE_PATTERN.fullmatch(payload):
            self._read_tag(*match.groups())

    def _read_tag(self, entity, tag, value):
        entity = entity.strip().casefold()
        value = value.strip()
        if entity in ("gameentity", self.game_entity_id):
            if tag == "STEP":
                self.step = value
            elif tag == "NUM_TURNS_IN_PLAY" and value.isascii() and value.isdecimal():
                self.turn = int(value)
            elif tag == "STATE" and value == "COMPLETE":
                self.finished = True
        elif tag == "CURRENT_PLAYER":
            if value == "1":
                self.current_player = entity
            elif value == "0":
                player = self._player_id(entity)
                if (self.current_player == entity or
                        player is not None and self._player_id(self.current_player) == player):
                    self.current_player = None
        elif tag == "MULLIGAN_STATE":
            self.mulligan[entity] = self.revision, value

    def _player_id(self, entity):
        if entity in self.player_ids:
            return self.player_ids[entity]
        matches = [player for player, name in self.names.items() if name == entity]
        return matches[0] if len(matches) == 1 else None

    def _local_player(self):
        known = [(player, name) for player, name in self.names.items()
                 if name and not name.startswith("unknown ")]
        if self.player_name:
            matches = [player for player, name in known if name == self.player_name]
            if len(matches) == 1:
                return matches[0]
        elif len(self.names) == 2 and len(known) == 1:
            return known[0][0]
        try:
            from src.client_session_tools import bound_game_info
            provider=getattr(self,'local_player_provider',None)
            info=(provider() if provider is not None else bound_game_info()) or {}
            local=str(info.get('local_player_id') or '')
            if info.get('scene')=='GAMEPLAY' and len(self.player_ids)==2 and local in self.player_ids.values():return local
        except Exception:pass
        raise MatchSnapshotUnavailable("player_identity_unknown")

    def _phase(self):
        if self.finished or self.step == "FINAL_GAMEOVER":
            return "finished"
        if self.step not in ("BEGIN_MULLIGAN", "MAIN_ACTION"):
            return "waiting"

        player = self._local_player()
        if self.step == "BEGIN_MULLIGAN":
            _, value = max((item for entity, item in self.mulligan.items()
                            if self._player_id(entity) == player), default=(0, None))
            return "mulligan" if value == "INPUT" else "waiting"
        if self.current_player is None:
            return "waiting"
        if self.current_player.isdecimal() and self.current_player not in self.player_ids:
            raise MatchSnapshotUnavailable("active_player_unknown")
        return ("player_turn" if self._player_id(self.current_player) == player
                else "opponent_turn")
