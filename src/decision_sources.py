"""Decision-source adapters share capture, evidence and the existing action validator."""

import os
from dataclasses import dataclass, replace
from pathlib import Path

from src.box_component_data import BoxComponentReader
from src.startup_dependencies import StartupDependencyError

LOCAL = "hearthmagician"
SOURCES = {"盒子通讯直读": "component", "OCR 识别": "ocr", "本地 AI": LOCAL}


def runtime_path(root):
    return Path(root) / "_internal" / "local_ai"


def preflight(source, root):
    if source in ("ocr", "component"):
        from src.startup_dependencies import component_box_pid

        return component_box_pid()
    if source != LOCAL:
        raise StartupDependencyError("未知决策来源")
    folder = runtime_path(root)
    for file in (
        "python.exe",
        "exp/autostone_gpu_server.py",
        "engine/Experiment.exe",
        "engine/upstream.json",
        "exp/decks/ladder-3722/mix-20261228b/decks.json",
        "weights/ema1301.pt",
        "manifest.json",
    ):
        if not (folder / file).is_file():
            raise StartupDependencyError("本地 AI 组件缺失，请安装带模型的版本。")
    return folder


class LocalReader(BoxComponentReader):
    def read_frame(self, frame, roi_supplier):
        return replace(
            super().read_frame(frame, roi_supplier),
            backend=LOCAL,
            preprocessing="public_state",
        )


@dataclass(frozen=True)
class DecisionSource:
    capture: object
    reader: object
    mulligan: object


def create_source(
    source,
    *,
    backend,
    config,
    parser,
    isolated,
    read_window,
    read_ui,
    state,
    logs,
    root,
):
    if source == "component":
        from src.box_component_data import BoxComponentCapture

        capture = BoxComponentCapture(
            os.environ["HS_BOX_COMPONENT_PACKET"],
            int(os.environ["HS_BOX_GAME_PID"]),
            logs,
            read_window,
        )
        reader = BoxComponentReader(backend)
    elif source == LOCAL:
        from src.game_state.displayed_match import DisplayedMatchReader
        from src.live_policy import LiveCapture
        from src.native_decision import NativePolicy

        ui = read_ui() if isolated else None
        if ui is None:
            raise StartupDependencyError("本地 AI 需要可读取的客户端局面")
        capture = LiveCapture(
            NativePolicy(root, logs),
            ui,
            state,
            read_window,
            DisplayedMatchReader(Path(logs)),
            root / "runtime",
        )
        from src.queue_mode import configured_queue_mode

        capture.single_game = os.environ.get("HS_LOCAL_SINGLE") == "1"
        capture.expected_type = (
            "GT_CASUAL" if configured_queue_mode() == "casual" else "GT_RANKED"
        )
        reader = LocalReader(backend)
    elif source == "ocr":
        from src.capture.box_window_capture import BoxWindowCapture
        from src.capture.desktop_capture import DesktopCapture
        from src.ocr.stable_reader import StableRecommendationReader

        capture = BoxWindowCapture() if isolated else DesktopCapture()

        def stable(opts):
            return StableRecommendationReader(
                opts,
                backend,
                text_normalizer=parser.normalize_action_text,
                required_headers=("打法参考A", "打法参考Ａ"),
            )

        single = stable(replace(config, stable_frames=1))
        return DecisionSource(
            capture,
            stable(replace(config, stable_frames=1)) if isolated else stable(config),
            single,
        )
    else:
        raise ValueError("unknown decision source")
    return DecisionSource(capture, reader, reader)
