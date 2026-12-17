"""Send structured recommendations to an offline client over a local mailbox."""

import argparse
from dataclasses import asdict
from pathlib import Path
import json
import math
import sys
import time
import uuid

from src.parser.recommendation_parser import RecommendationParseError, RecommendationParser
from src.recommendation_models import ActionKind, OcrEvidence


PROTOCOL = "hslegendarriver.message.v1"
CLIENT = "solostone"
PHASES = {"idle", "mulligan", "player_turn", "opponent_turn", "finished"}


class MessageError(RuntimeError):
    pass


class MessageClient:
    def __init__(self, root: Path, timeout: float = 5.0):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("回执等待时间必须大于零")
        self.root = root.resolve()
        self.timeout = timeout

    def status(self) -> dict:
        try:
            status = self._read_object(self.root / "status.json")
        except FileNotFoundError as exc:
            raise MessageError("未找到 SoloStone 离线接收端的 status.json") from exc

        if (status.get("protocol") != PROTOCOL or status.get("client") != CLIENT
                or status.get("offline") is not True):
            raise MessageError("接收端没有声明兼容的 SoloStone 离线协议")

        session = status.get("session_id")
        phase = status.get("phase")
        match = status.get("match_id")
        if not (
            isinstance(session, str) and session.strip()
            and isinstance(phase, str) and phase in PHASES
            and (phase == "idle" or isinstance(match, str) and match.strip())
            and type(status.get("turn")) is int and status["turn"] >= 0
            and type(status.get("revision")) is int and status["revision"] >= 0
        ):
            raise MessageError("接收端状态缺少有效的对局、阶段或局面版本")
        return status

    def apply_recommendation(
        self, text: str, *, observed_status: dict | None = None
    ) -> dict:
        status = self.status()
        if observed_status is not None:
            version_keys = ("session_id", "match_id", "turn", "revision")
            if any(observed_status.get(key) != status[key] for key in version_keys):
                raise MessageError("推荐对应的局面已变化")
        evidence = OcrEvidence(
            frame_id="message-text", created_at=time.time(), lines=(),
            normalized_text=text, confidence=1.0,
            backend="message", preprocessing="text",
        )
        action = RecommendationParser().parse(evidence, status["turn"], status["revision"])
        required_phase = "mulligan" if action.action == ActionKind.MULLIGAN else "player_turn"
        if status["phase"] != required_phase:
            raise MessageError(f"当前对局阶段 {status['phase']} 与推荐动作不匹配")
        return self._send(status, "action", {
            "kind": action.action.value,
            "source": asdict(action.source) if action.source else None,
            "target": asdict(action.target) if action.target else None,
            "destination": asdict(action.destination) if action.destination else None,
            "mulligan_slots": list(action.mulligan_slots),
            "card_type": action.card_type,
        })

    def next_game(self) -> dict:
        status = self.status()
        if status["phase"] != "finished":
            raise MessageError("当前对局尚未结算")
        return self._send(status, "next_game")

    def _send(self, status: dict, kind: str, action: dict | None = None) -> dict:
        inbox, outbox = self.root / "requests", self.root / "responses"
        if not inbox.is_dir() or not outbox.is_dir():
            raise MessageError("SoloStone 接收端尚未准备好 requests 和 responses 目录")

        request_id = uuid.uuid4().hex
        message = {
            "protocol": PROTOCOL,
            "request_id": request_id,
            "session_id": status["session_id"],
            "match_id": status["match_id"],
            "turn": status["turn"],
            "expected_revision": status["revision"],
            "expires_at": time.time() + self.timeout,
            "type": kind,
        }
        if action is not None:
            message["action"] = action

        published = inbox / f"{request_id}.json"
        draft = inbox / f"{request_id}.tmp"
        with draft.open("x", encoding="utf-8") as stream:
            json.dump(message, stream, ensure_ascii=False, allow_nan=False)
        draft.replace(published)

        deadline = time.monotonic() + self.timeout
        response_path = outbox / f"{request_id}.json"
        while True:
            try:
                response = self._read_object(response_path)
            except FileNotFoundError:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(0.05, remaining))
                    continue
                try:
                    published.unlink(missing_ok=True)
                except PermissionError:
                    pass  # The receiver may already have claimed the request.
                raise MessageError(f"回执超时，执行状态未知。请求编号 {request_id}") from None
            if (
                response.get("protocol") != PROTOCOL
                or response.get("request_id") != request_id
                or response.get("session_id") != status["session_id"]
                or type(response.get("accepted")) is not bool
            ):
                raise MessageError("回执与本次请求不匹配，执行状态未知")
            if not response["accepted"]:
                diagnostic = response.get("error")
                raise MessageError(f"接收端拒绝请求：{diagnostic or '未给出原因'}")
            return response

    @staticmethod
    def _read_object(path: Path) -> dict:
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise MessageError(f"{path.name} 包含无效的 JSON") from exc
        if not isinstance(value, dict):
            raise MessageError(f"{path.name} 必须包含 JSON 对象")
        return value


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="main.py message", description="通过本地 MESSAGE 协议向 SoloStone 离线接收端提交动作")
    parser.add_argument("--root", type=Path, required=True, help="离线接收端的消息目录")
    parser.add_argument("--timeout", type=float, default=5.0, help="等待回执的秒数")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="读取离线接收端状态")
    apply = commands.add_parser("apply", help="解析并提交一条推荐动作")
    apply.add_argument("--file", default="-", help="推荐文字的 UTF-8 文件，默认从标准输入读取")
    commands.add_parser("next-game", help="请求结束后的下一局离线对战")
    args = parser.parse_args(argv)

    try:
        client = MessageClient(args.root, timeout=args.timeout)
        if args.command == "status":
            result = client.status()
        elif args.command == "next-game":
            result = client.next_game()
        else:
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig")
            result = client.apply_recommendation(text)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (MessageError, RecommendationParseError, ValueError, OSError) as exc:
        print(f"MESSAGE：{exc}", file=sys.stderr)
        return 1
