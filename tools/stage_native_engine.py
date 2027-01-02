"""Build the pinned simulator with an additional private stdio entry point."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

from prepare_local_ai import REV, ROOT


def stage_catalog(source, lab):
    """Compile two isolated catalog lookups. Never edit the pinned checkout or its random pools."""
    src = source / "fasterstone/engine/SabberStoneCore/src"
    extra = lab / "decision-catalog"
    extra.mkdir(exist_ok=True)
    cards = (src / "Model/Cards.cs").read_text(encoding="utf8")
    old = "return Data.Cards[cardId];"
    if cards.count(old) != 1 or cards.count("public static Card FromAssetId(int assetId)") != 1:
        raise ValueError("unexpected simulator catalog")
    cards = cards.replace(old, "return LiveExtras.TryGetValue(cardId, out var extra) ? extra : Data.Cards[cardId];")
    cards = cards.replace("public static Card FromId(string cardId)", """
        internal static readonly Dictionary<string,Card> LiveExtras = new Dictionary<string,Card>();
        internal static readonly Dictionary<int,Card> LiveAssets = new Dictionary<int,Card>();
        public static Card FromId(string cardId)""")
    if cards.count("if (assetId == 807)") != 1 or "LiveAssets =" not in cards:
        raise ValueError("unexpected simulator lookup")
    cards = cards.replace("if (assetId == 807)", """if (LiveAssets.TryGetValue(assetId, out var extra)) return extra;
            if (assetId == 807)""")
    (extra / "Cards.cs").write_text(cards, encoding="utf8")
    targets = extra / "Catalog.targets"
    targets.write_text("""<Project>
  <ItemGroup Condition="'$(MSBuildProjectName)' == 'SabberStoneCore'">
    <Compile Remove="src/Model/Cards.cs" />
    <Compile Include="$(MSBuildThisFileDirectory)Cards.cs" />
  </ItemGroup>
</Project>""", encoding="utf8")
    return targets


def build(out):
    lab = ROOT / ".local-lab"
    source = lab / "HearthMagician"
    exp = source / "exp"
    project = lab / "native-build"
    project.mkdir(exist_ok=True)
    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source, text=True
        ).strip()
        != REV
    ):
        raise ValueError("unexpected revision")
    subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--", "exp", "fasterstone"],
        cwd=source,
        check=True,
    )
    for path in [*exp.glob("*.cs"), exp / "Experiment.csproj"]:
        shutil.copy2(path, project / path.name)
    for rel in subprocess.check_output(
        ["git", "ls-files", "exp/**/*.cs"], cwd=source, text=True
    ).splitlines():
        path = project / Path(rel).relative_to("exp")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, path)
    play = (exp / "AutoStonePlay.cs").read_text(encoding="utf8")
    preset = play[
        play.index("            var settings =") : play.index(
            "            ImportedDeck Pick"
        )
    ]
    bridge = (ROOT / "tools/NativeDecision.cs").read_text(encoding="utf8")
    (project / "NativeDecision.cs").write_text(
        bridge.replace("// UPSTREAM_PRESET", preset), encoding="utf8"
    )
    for f, old, new in [
        (
            "FairWorld.cs",
            "internal static string[] PublicPlayed(Controller foe) =>",
            "internal static string[] PublicPlayed(Controller foe) => LiveEvidence(foe) ??",
        ),
        (
            "AutoStoneTurnEval.cs",
            "rootOppPlayed = CollectOpponentPlays(rootHistory, owner, hidden);",
            "rootOppPlayed = LiveEvidence(owner.Opponent) ?? CollectOpponentPlays(rootHistory, owner, hidden);",
        ),
        (
            "AutoStoneGpuClient.cs",
            "private Dictionary<string, int> Vocabulary()",
            "internal bool HearthBeatKnows(string id) => Vocabulary().ContainsKey(id);\n        private Dictionary<string, int> Vocabulary()",
        ),
        (
            "Experiment.cs",
            'if (args.FirstOrDefault() == "autostone-play")',
            'if (args.FirstOrDefault() == "hb") return TurnValueExperiment.HearthBeat(args[1..]);\n        if (args.FirstOrDefault() == "autostone-play")',
        ),
        (
            "AutoStoneExternal.cs",
            "private static Dictionary<string, object> ActionView",
            "public static Dictionary<string, object> ActionView",
        ),
    ]:
        path = project / f
        s = path.read_text(encoding="utf8")
        if s.count(old) != 1:
            raise ValueError(f"unexpected simulator entry in {f}")
        path.write_text(s.replace(old, new), encoding="utf8")
    dest = out / "engine"
    subprocess.run(
        [
            "dotnet",
            "publish",
            str(project / "Experiment.csproj"),
            "-c",
            "Release",
            "--no-self-contained",
            "-p:FasterStone=" + str(source / "fasterstone"),
            "-p:NuGetAudit=false",
            "-p:CustomAfterMicrosoftCommonTargets=" + str(stage_catalog(source, lab)),
            "-p:DebugType=None",
            "-p:PathMap=" + str(ROOT) + "=/src",
            "-o",
            str(dest),
        ],
        check=True,
    )
    (out / "exp").mkdir(parents=True, exist_ok=True)
    for file in [
        exp / name
        for name in ("autostone_gpu_server.py", "autostone_fast_inference.py")
    ]:
        (out / "exp" / file.name).write_bytes(
            subprocess.check_output(
                ["git", "show", REV + ":exp/" + file.name], cwd=source
            )
        )
    for file in exp.glob("*.json"):
        shutil.copy2(file, out / "exp")
    shutil.copytree(exp / "decks", out / "exp/decks", dirs_exist_ok=True)
    (out / "NOTICE.txt").write_text(
        "HearthMagician AGPL-3.0, local stdio adapter added to simulator.\nhttps://github.com/RitianLuo/HearthMagician/tree/"
        + REV
        + "\nema1301.pt from ladder-37.2.2\n",
        encoding="utf8",
    )
    for rel in ("NOTICE", "fasterstone/NOTICE", "fasterstone/LICENSE-ADDITIONAL-PERMISSION.md"):
        shutil.copy2(source / rel, out / rel.replace("/", "-"))
    shutil.copytree(source / "fasterstone/LICENSES", out / "fasterstone-LICENSES")
    (dest / "upstream.json").write_text(
        json.dumps({"revision": REV, "preset": "legend", "layout": 9})
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
