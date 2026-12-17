"""Application adapters for typed Power.log records and incremental batches."""
from pathlib import Path
from constants.constants import *
from power_log import find_latest_power_log
from src.log_tail import LogTail
from src.game_state.entity_reference import entity_identity
from src.game_state.power_records import (
    parse_power_record, GAME_ENTITY_PATTERN, PLAYER_PATTERN,
    PLAYER_ID_PATTERN, TAG_CHANGE_PATTERN, RESET_GAME, FULL_UPDATE,
)

LOG_LINE_RESET_GAME = RESET_GAME
LOG_LINE_FULL_ENTITY_UPDATE = FULL_UPDATE


class LineInfoContainer:
    def __init__(self, line_type, **fields):
        self.line_type = line_type
        self.info_dict = dict(fields)

    def __str__(self):
        fields = ", ".join(f"{key}={value}" for key, value in self.info_dict.items())
        return f"{self.line_type}: {fields}"


class LogInfoContainer:
    def __init__(self, log_type, source_path=None):
        self.log_type = log_type
        self.source_path = Path(source_path) if source_path is not None else None
        self.message_list = []

    def append_info(self, message):
        self.message_list.append(message)

    @property
    def length(self):
        return len(self.message_list)

    @property
    def session_id(self):
        return self.source_path.parent.name if self.source_path else "unknown-session"


def fetch_entity_id(reference):
    return entity_identity(reference)


def parse_line(raw):
    record = parse_power_record(raw)
    if record is None:
        return None
    return LineInfoContainer(record.kind, **record.fields)


def log_iter_func(log_root=HEARTHSTONE_LOG_ROOT):
    tail = LogTail(lambda: find_latest_power_log(log_root), latest_game_only=True)
    while True:
        try:
            lines = tail.poll()
        except OSError:
            yield LogInfoContainer(LOG_CONTAINER_ERROR, tail.path)
            continue
        batch = LogInfoContainer(LOG_CONTAINER_INFO if tail.available else LOG_CONTAINER_ERROR, tail.path)
        batch.message_list = [record for line in lines if (record := parse_line(line.text)) is not None]
        yield batch
