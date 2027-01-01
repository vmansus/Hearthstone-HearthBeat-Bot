"""CPU policy service. JSON lines over private parent/child pipes only."""
import json
import os
import sys
from hashlib import sha256
from pathlib import Path

DIGEST = "ca867a5a6c9a1360072ed18a6ecc2640512b0b5570cde7432cdb9fe0dcd30376"


class Policy:
    def __init__(self, root):
        checkpoint = root / "weights" / "ema1301.pt"
        if sha256(checkpoint.read_bytes()).hexdigest() != DIGEST:
            raise ValueError("ema1301 hash mismatch")
        os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = "1"
        sys.path.insert(0, str(root / "exp"))
        import torch
        import train_autostone as engine

        torch.set_num_threads(2)
        self.torch, self.engine = torch, engine
        self.model, self.vocab = engine.load_checkpoint(checkpoint, torch.device("cpu"))
        self.model.eval()

    def choose(self, sample):
        torch, cfg = self.torch, self.model.config
        with torch.inference_mode():
            row = self.engine.encode_state(sample, self.vocab, config=cfg)
            batch = self.engine.pack_states([row], torch.device("cpu"), config=cfg)
            logits = self.model(batch, return_aux=False)["policy_logits"][
                0, : len(sample["Actions"])
            ]
            if not torch.isfinite(logits).all():
                raise ValueError("nonfinite policy")
            return int(logits.argmax().item())


if __name__ == "__main__":
    root=Path(__file__).resolve().parent
    policy=Policy(root)
    print("ready",flush=True)
    for line in sys.stdin:
        sample=json.loads(line)
        print(policy.choose(sample),flush=True)
