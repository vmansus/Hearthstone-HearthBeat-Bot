"""Local-only selector. Run with .local-lab/venv/Scripts/python.exe local_lab.py."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from src.local_decision import LAB, ComponentFrame, Policy, action_text, decide
from src.parser.recommendation_parser import RecommendationParser


def evaluate(search, seeds):
    if not 1 <= seeds <= 1000:
        raise ValueError("seeds must be 1..1000")
    from hashlib import sha256

    from src.model_service import DIGEST

    ckpt = "weights/ema1301.pt"
    if sha256((LAB / ckpt).read_bytes()).hexdigest() != DIGEST:
        raise ValueError("checkpoint mismatch")
    out = f"runs/ema1301/{search}-{time.time_ns()}.jsonl"
    args = [
        sys.executable,
        "exp/eval_autostone.py",
        "--ckpt",
        ckpt,
        "--opp-ckpt",
        ckpt,
        "--device",
        "cpu",
        "--no-bf16",
        "--procs",
        "1",
        "--lethal-ms",
        "0",
        "--seeds",
        str(seeds),
        "--out",
        out,
    ]
    if search == "bridge":
        from src.local_duel import serve

        server = serve()
        print(
            "Native simulator reports the primary seat. HearthBeat plays the opposite seat.",
            flush=True,
        )
        del args[args.index("--opp-ckpt") : args.index("--opp-ckpt") + 2]
        args += [
            "--deck-swap",
            "--decks",
            "harold-cthun",
            "--workers",
            "2",
            "--first",
            "8040000",
            "--rollout-k",
            "1",
            "--search-opt",
            f"opp_external={server.server_address[1]}",
        ]
    elif search == "chef":
        args += [
            "--decks",
            "mix-20261228b",
            "--workers",
            "6",
            "--first",
            "7915000",
            "--primary-decks",
            "../primary.json",
            "--rollout-k",
            "1",
        ]
    else:
        args += [
            "--deck-swap",
            "--decks",
            "harold-cthun",
            "--workers",
            "4",
            "--first",
            "8020000",
            "--rollout-k",
            "8",
            "--opp-search-mode",
            "gumbel",
            "--opp-rollout-k",
            "1",
        ]
        for opt in (
            "gumbel_scale=0",
            "ev_rerank_top=4",
            "ev_worlds=3",
            "turn_search=8",
            "turn_final=4",
            "reply_hands=head",
            "reply_draws=16",
            "reply_view=own",
        ):
            args += ["--search-opt", opt]
    if search == "light":
        for old, new in (
            ("8020000", "8030000"),
            ("turn_search=8", "turn_search=2"),
            ("turn_final=4", "turn_final=2"),
            ("ev_worlds=3", "ev_worlds=1"),
            ("ev_rerank_top=4", "ev_rerank_top=2"),
            ("reply_draws=16", "reply_draws=1"),
        ):
            args[args.index(old)] = new
        args[args.index("--rollout-k") + 1] = "2"
    print(out, flush=True)
    try:
        subprocess.run(
            args,
            cwd=LAB,
            check=True,
            env=dict(
                os.environ,
                TORCH_FORCE_WEIGHTS_ONLY_LOAD="1",
                OMP_NUM_THREADS="2",
                MKL_NUM_THREADS="2",
                DOTNET_PROCESSOR_COUNT="4",
                PYTHONUTF8="1",
            ),
        )
    finally:
        if search == "bridge":
            server.shutdown()
            server.server_close()
            print("HearthBeat actions", dict(server.counts))
            if (LAB / out).is_file():
                results = [
                    json.loads(line) for line in (LAB / out).read_text().splitlines()
                ]
                valid = [r for r in results if r["Winner"] in (1, 2)]
                wins = sum(r["Winner"] != r["Seat"] for r in valid)
                print(
                    f"HearthBeat wins {wins}/{len(valid)}, excluded {len(results) - len(valid)}"
                )


def replay(source, record, policy):
    if source == "box":
        data = record["box"]
        frame = ComponentFrame(
            "replay", time.time(), None, "", "", action_text(data), data
        )
        return decide(source, box_frame=frame)
    s = json.loads(
        json.dumps(record["state"]), object_hook=lambda d: SimpleNamespace(**d)
    )
    return decide(source, state=s, ui=record["ui"], policy=policy)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--panel", action="store_true")
    parser.add_argument("--source", choices=("box", "hearthmagician"), default="box")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path(__file__).parent / "tests" / "decision_sample.fixture",
    )
    parser.add_argument("--evaluate", choices=("chef", "light", "search", "bridge"))
    parser.add_argument("--seeds", type=int, default=3)
    args = parser.parse_args()
    if args.panel:
        from src.decision_panel import show

        show(args.input)
        return
    if args.evaluate:
        if args.source != "hearthmagician":
            parser.error("simulation requires --source hearthmagician")
        evaluate(args.evaluate, args.seeds)
    else:
        policy = Policy() if args.source == "hearthmagician" else None
        for record in json.loads(args.input.read_text(encoding="utf-8")):
            result = replay(args.source, record, policy)
            action = RecommendationParser().parse(
                result, record["state"]["game_num_turns_in_play"], 0
            )
            print(
                result.backend,
                action.action.value,
                result.normalized_text,
                result.component_action,
            )


if __name__ == "__main__":
    main()
