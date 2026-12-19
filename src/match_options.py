"""Validated match options shared by the console and CLI runner."""

from dataclasses import dataclass
import json
from pathlib import Path
import sys


from src.app_paths import config_path
CONFIG_PATH = config_path(Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
               else Path(__file__).resolve().parents[1])
EMOTES = ("hello", "thanks", "well_played", "wow", "oops", "threaten")


@dataclass(frozen=True)
class MatchOptions:
    rank_hold_enabled: bool = False
    auto_concede_enabled: bool = False
    auto_concede_threshold: int = 10
    start_emote_enabled: bool = False
    start_emote: str = "hello"
    end_emote_enabled: bool = False
    end_emote: str = "well_played"

    natural_enabled: bool = False
    natural_hand: bool = True
    natural_board: bool = True
    natural_idle: bool = True
    natural_timing: bool = True
    natural_emote_enabled: bool = False
    natural_emote: str = "thanks"
    natural_emote_max_per_game: int = 5
    natural_emote_interval_seconds: int = 30
    natural_reply_enabled: bool = False
    natural_reply_emote: str = "same"
    natural_reply_delay_seconds: int = 3
    natural_frequency: str = "low"

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("配置必须是对象")
        enabled_keys = ("rank_hold_enabled", "auto_concede_enabled", "start_emote_enabled",
                        "end_emote_enabled", "natural_enabled", "natural_hand", "natural_board",
                        "natural_idle", "natural_timing", "natural_emote_enabled", "natural_reply_enabled")
        for key in enabled_keys:
            if key in data and not isinstance(data[key], bool):
                raise ValueError(f"{key} 必须是布尔值")
        threshold = data.get("auto_concede_threshold", 10)
        if type(threshold) is not int or not 0 <= threshold <= 100:
            raise ValueError("投降胜率阈值必须是 0 到 100 的整数")
        if data.get("natural_frequency", "low") not in ("low", "medium", "high"):
            raise ValueError("自然操作频率必须是少量、适中或较多")
        for key in ("start_emote", "end_emote", "natural_emote"):
            if key in data and data[key] not in EMOTES:
                raise ValueError(f"{key} 不是支持的表情")
        for key,low,high in (("natural_emote_max_per_game",1,50),
                             ("natural_emote_interval_seconds",5,600),
                             ("natural_reply_delay_seconds",1,15)):
            value=data.get(key,cls.__dataclass_fields__[key].default)
            if type(value) is not int or not low<=value<=high:
                raise ValueError(f"{key} 必须是 {low} 到 {high} 的整数")
        if data.get('natural_reply_emote','same') not in ('same',*EMOTES):
            raise ValueError('回应表情无效')
        return cls(**{key: data[key] for key in cls.__dataclass_fields__
                      if key in data})

    def as_dict(self):
        return {key: getattr(self, key) for key in self.__dataclass_fields__}


def load_match_options(path=CONFIG_PATH):
    try:
        return MatchOptions.from_dict(json.loads(Path(path).read_text(
            encoding="utf8")))
    except (OSError, json.JSONDecodeError, ValueError):
        return MatchOptions()
