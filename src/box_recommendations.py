"""Expose read-only HSAng recommendations as JSON for local callers."""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import time

from constants.constants import HEARTHSTONE_LOG_ROOT, YOUR_NAME
from src.capture.box_window_capture import BoxWindowCapture
from src.capture.desktop_capture import CaptureEnvironmentError, DesktopCapture
from src.game_state.displayed_match import DisplayedMatchReader, MatchSnapshotUnavailable
from src.ocr.paddle_adapter import OcrUnavailableError, PaddleOcrAdapter
from src.ocr.stable_reader import OcrRejectedError, StableRecommendationReader
from src.parser.recommendation_parser import RecommendationParseError, RecommendationParser
from src.recommendation_config import RecommendationConfig
from src.recommendation_models import ActionKind


def main(argv):
    cli = argparse.ArgumentParser(
        prog="main.py box", description="只读识别网易炉石盒子的推荐打法")
    source = cli.add_mutually_exclusive_group()
    source.add_argument("--window-only", action="store_true", help="只读取游戏和内嵌盒子的窗口合成画面")
    source.add_argument("--image", type=Path, help="诊断单张截图，结果标记为离线")
    cli.add_argument("--watch", action="store_true", help="持续输出变化，并在推荐失效时输出状态")
    cli.add_argument("--log-root", type=Path, help="watch 使用的炉石 Logs 目录")
    cli.add_argument("--player-name", help="日志中双方名称都可见时，用完整昵称识别本方")
    args = cli.parse_args(argv)
    if args.image and args.watch:
        cli.error("--image 只支持单次读取")
    if not args.watch and (args.log_root or args.player_name):
        cli.error("--log-root 和 --player-name 仅用于 --watch")

    parser = RecommendationParser()
    reader = StableRecommendationReader(
        RecommendationConfig(), PaddleOcrAdapter(),
        text_normalizer=parser.normalize_action_text,
        required_headers=("打法参考A", "打法参考Ａ"))
    desktop, window = DesktopCapture(), BoxWindowCapture()
    sources = [("box_window", window)] if args.window_only else [
        ("visible_desktop", desktop), ("box_window", window)]
    watch = None
    if args.watch:
        configured_name = (None if YOUR_NAME in ("YOURNAME#1234", "ChangeThis#54321")
                           else YOUR_NAME)
        match_reader = DisplayedMatchReader(
            args.log_root or _default_log_root(), args.player_name or configured_name)
        watch = BoxWatch(match_reader.snapshot)
    last = None
    try:
        if args.image:
            frame = desktop.from_file(args.image)
            evidence = reader.read_frame(frame, desktop.crop_recommendation)
            print(json.dumps(_recommendation(parser, evidence, frame, "image"), ensure_ascii=False))
            return 0
        while True:
            if watch is None:
                result = _read_sources(sources, parser, reader)
            else:
                result = watch.poll(
                    lambda snapshot: _read_sources(sources, parser, reader, snapshot))
            key = (result["status"], result.get("recommendation"), result.get("reason"),
                   result.get("source"), result.get("size"), result.get("dpi"),
                   result.get("snapshot"))
            if key != last:
                print(json.dumps(result, ensure_ascii=False), flush=True)
                last = key
            if not args.watch:
                return 0 if result["status"] == "recommendation" else 1
            time.sleep(0.25)
    except KeyboardInterrupt:
        return 0
    except (CaptureEnvironmentError, OcrRejectedError, OcrUnavailableError,
            RecommendationParseError, OSError) as exc:
        print(json.dumps({"status": "unavailable", "reason": str(exc)},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        window.close()


def _default_log_root():
    import psutil
    import pywintypes
    import win32process
    from get_screen import get_HS_hwnd, get_bound_client

    bound = get_bound_client()
    if bound is not None:
        return Path(bound.executable).parent / "Logs"

    hwnd = get_HS_hwnd()
    if hwnd:
        try:
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            executable = Path(psutil.Process(pid).exe())
            if executable.name.casefold() == "hearthstone.exe":
                return executable.parent / "Logs"
        except (OSError, psutil.Error, pywintypes.error):
            pass
    configured = Path(HEARTHSTONE_LOG_ROOT)
    if configured.is_dir():
        return configured
    program_files = os.environ.get("ProgramFiles(x86)")
    return Path(program_files) / "Hearthstone" / "Logs" if program_files else configured


class BoxWatch:
    def __init__(self, state_supplier):
        self.state_supplier = state_supplier
        self.last = None

    def poll(self, read_recommendation):
        try:
            before = self.state_supplier()
            if before.phase not in ("mulligan", "player_turn"):
                return self._unavailable("not_player_turn", before)
            result = read_recommendation(before)
            after = self.state_supplier()
        except MatchSnapshotUnavailable as exc:
            return self._unavailable(str(exc))

        if after != before:
            return self._unavailable("position_changed_during_capture", after)
        if result["status"] != "recommendation":
            return {**result, "snapshot": asdict(before)}
        required_phase = ("mulligan" if result["action"] == ActionKind.MULLIGAN.value
                          else "player_turn")
        if before.phase != required_phase:
            return self._unavailable("recommendation_phase_mismatch", before)

        instruction = "".join(result["recommendation"].split())
        fingerprint = (instruction, result["frame_hash"])
        if self.last is not None:
            previous, previous_fingerprint = self.last
            if previous != before and previous_fingerprint == fingerprint:
                return self._unavailable("recommendation_panel_unchanged", before)
        self.last = before, fingerprint
        return {**result, "snapshot": asdict(before)}

    @staticmethod
    def _unavailable(reason, snapshot=None):
        return {"status": "unavailable", "reason": reason,
                "snapshot": asdict(snapshot) if snapshot else None}


def _read_sources(sources, parser, reader, snapshot=None):
    failures = {}
    for name, capture in sources:
        def frame_supplier():
            nonlocal frame
            frame = capture.capture()
            return frame

        frame = None
        try:
            evidence = reader.read(frame_supplier, capture.crop_recommendation)
            return _recommendation(parser, evidence, frame, name, snapshot)
        except (CaptureEnvironmentError, OcrRejectedError, RecommendationParseError) as exc:
            failures[name] = str(exc)
    return {"status": "unavailable", "reason": failures}


def _recommendation(parser, evidence, frame, source, snapshot=None):
    turn, revision = (snapshot.turn, snapshot.revision) if snapshot else (0, 0)
    action = parser.parse(evidence, turn, revision)
    geometry = frame.window_geometry
    return {
        "status": "recommendation",
        "source": source,
        "live": source != "image",
        "captured_at": frame.captured_at,
        "frame_hash": frame.exact_hash,
        "confidence": evidence.confidence,
        "recommendation": action.normalized_instruction,
        "action": action.action.value,
        "source_slot": asdict(action.source) if action.source else None,
        "target_slot": asdict(action.target) if action.target else None,
        "destination_slot": asdict(action.destination) if action.destination else None,
        "mulligan_slots": action.mulligan_slots,
        "size": geometry.size if geometry else None,
        "dpi": geometry.dpi if geometry else None,
    }
