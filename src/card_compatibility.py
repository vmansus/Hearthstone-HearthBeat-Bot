"""Local AI metadata, immutable model coverage and live-only card supplements."""

import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

URL = "https://api.hearthstonejson.com/v1/latest/zhCN/cards.json"
LIMIT = 32 * 1024 * 1024
LOG = logging.getLogger(__name__)
KEYWORDS = {
    "RUSH": "突袭",
    "TAUNT": "嘲讽",
    "CHARGE": "冲锋",
    "DIVINE_SHIELD": "圣盾",
    "STEALTH": "潜行",
    "LIFESTEAL": "吸血",
    "POISONOUS": "剧毒",
    "WINDFURY": "风怒",
}


def atomic_write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.close()
            os.replace(tmp, path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def rows(raw):
    data = json.loads(raw)
    if not isinstance(data, list) or not all(
        isinstance(c, dict)
        and isinstance(c.get("id"), str)
        and isinstance(c.get("dbfId"), int)
        and isinstance(c.get("name"), str)
        for c in data
    ):
        raise ValueError("invalid card catalog")
    result = {c["id"]: c for c in data}
    if len(result) != len(data) or not {"GAME_005", "HERO_06"} <= result.keys():
        raise ValueError("incomplete card catalog")
    return result


def refresh(path, baseline, force=False):
    """Network access happens only off the decision path. Apply next startup."""
    try:
        if not force and path.exists() and time.time() - path.stat().st_mtime < 86400:
            return
        with urllib.request.urlopen(URL, timeout=10) as response:
            if not response.url.startswith("https://api.hearthstonejson.com/v1/"):
                raise ValueError("unexpected metadata host")
            raw = response.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("oversized catalog")
        incoming = rows(raw)
        if len(incoming) < len(baseline) or any(
            incoming[k]["dbfId"] != baseline[k]["dbfId"]
            for k in baseline.keys() & incoming.keys()
        ):
            raise ValueError("catalog regressed or changed identities")
        atomic_write(path, raw)
    except (OSError, ValueError, TypeError) as exc:
        LOG.warning("卡牌资料更新跳过，沿用本地版本：%s", exc)


def simple_minion(c):
    """Admit printed stats and exact, engine-supported evergreen keywords only."""
    if (
        not c
        or c.get("type") != "MINION"
        or (not c.get("collectible") and c.get("id") != "DRG_065")
    ):
        return None
    try:
        keys = c.get("mechanics", [])
        if not isinstance(keys, list) or not set(keys) <= KEYWORDS.keys():
            return None
        text = re.sub(r"</?b>|[\s，,、。]", "", c.get("text", ""))
        for k in keys:
            if KEYWORDS[k] not in text:
                return None
            text = text.replace(KEYWORDS[k], "", 1)
        if text or any(
            c.get(k) for k in ("spellDamage", "overload", "runeCost", "multiClassGroup")
        ):
            return None
        if not all(type(c[k]) is int for k in ("cost", "attack", "health", "dbfId")):
            return None
        races = list(
            dict.fromkeys(([c["race"]] if c.get("race") else []) + c.get("races", []))
        )
        if not all(
            isinstance(s, str) and re.fullmatch("[A-Z_]+", s)
            for s in [c["cardClass"], *races]
        ):
            return None
        return {
            "id": c["id"],
            "dbf": c["dbfId"],
            "name": c["name"],
            "cost": c["cost"],
            "attack": c["attack"],
            "health": c["health"],
            "hero": c["cardClass"],
            "races": races,
            "keywords": keys,
        }
    except (KeyError, TypeError, ValueError):
        return None


class CardCoverage:
    def __init__(self, engine, root, data, *, update=True):
        self.engine = engine
        self.data = Path(data) / "local-ai"
        path = self.data / "cards.zhCN.json"
        self.cards = rows((Path(root) / "cards.json").read_bytes())
        invalid = False
        if path.exists():
            try:
                cached = rows(path.read_bytes())
                self.cards.update(
                    {
                        k: v
                        for k, v in cached.items()
                        if k not in self.cards or v["dbfId"] == self.cards[k]["dbfId"]
                    }
                )
            except (ValueError, OSError):
                LOG.warning("卡牌缓存无效，使用内置资料")
                invalid = True
        self.checked = {}
        self.report = {"deck": [], "encounters": {}, "fallbacks": []}
        if update:
            threading.Thread(
                target=refresh, args=(path, self.cards, invalid), daemon=True
            ).start()

    def save(self):
        try:
            atomic_write(
                self.data / "compatibility.json",
                json.dumps(self.report, ensure_ascii=False, indent=2).encode("utf8"),
            )
        except OSError as exc:
            LOG.warning("兼容性报告写入失败：%s", exc)

    def deck(self, code):
        result = self.engine.request({"inspectDeck": True, "deck": code})["coverage"]
        by_dbf = {c["dbfId"]: k for k, c in self.cards.items()}
        for row in result:
            row["label"] = row["id"] or by_dbf.get(row["dbf"], str(row["dbf"]))
        self.report["deck"] = result
        self.save()
        missing = [c["label"] for c in result if not c["supported"]]
        unknown = [c["label"] for c in result if not c["known"]]
        print(
            f"卡组兼容性（不同卡牌含备牌）· 模拟器 {len(result) - len(missing)}/{len(result)}"
            f" · 模型词表 {len(result) - len(unknown)}/{len(result)}",
            flush=True,
        )
        if unknown:
            print("模型词表未覆盖：" + "、".join(unknown), flush=True)
        if missing:
            print("模拟器未实现：" + "、".join(missing), flush=True)

    def inspect(self, request):
        items = list(request.get("hand", [])) + list(request.get("offers", []))
        for side in ("own", "enemy"):
            group = request.get(side) or {}
            items.extend(group.get("board", []))
            items.append(group.get("weapon"))
        ids = {x["card"] for x in items if x and x.get("card")}
        new = sorted(ids - self.checked.keys())
        if new:
            additions = [m for k in new if (m := simple_minion(self.cards.get(k)))]
            result = self.engine.request({"inspectCards": new, "additions": additions})
            changed = False
            for row in result["coverage"]:
                k = row["id"]
                self.checked[k] = row
                if row["known"] and row["native"] and row["supported"]:
                    continue
                name = self.cards.get(k, {}).get("name", k)
                self.report["encounters"][k] = dict(
                    row, name=name, turn=request.get("turn")
                )
                changed = True
                status = (
                    "基础规则补充"
                    if row["extra"]
                    else "已实现"
                    if row["supported"]
                    else "未实现"
                )
                from src.historical_choices import PAIRS, parent
                if not row["supported"] and parent(k) in PAIRS:
                    status = "缺失，已启用本地抉择规则"
                print(
                    f"卡牌兼容性 · {name} ({k}) · 模拟器{status} · 模型词表"
                    + ("已收录" if row["known"] else "未收录"),
                    flush=True,
                )
            if changed:
                self.save()
        return {k for k in ids if not self.checked[k]["supported"]}

    def reduced_hand(self, request, missing):
        # Keep every board entity. Only omit unplayable, unmodelled hand slots.
        if request.get("offers") or request.get("mulligan") or request.get("observe"):
            return None
        for side in ("own", "enemy"):
            group = request.get(side) or {}
            if any(
                c and c.get("card") in missing
                for c in [*group.get("board", []), group.get("weapon")]
            ):
                return None
        hand = request.get("hand", [])
        excluded = {c["id"] for c in hand if c["card"] in missing}
        if not excluded:
            return None
        allowed = [
            m
            for m in request.get("allowed", [])
            if m.get("source") not in excluded and m.get("target") not in excluded
        ]
        if not any(m["kind"] != "end" for m in allowed):
            return None
        return dict(
            request, hand=[c for c in hand if c["id"] not in excluded], allowed=allowed
        )

    def fallback(self, request, missing, preferred=None):
        if request.get("observe"):
            return {"ignored": True}
        offers = request.get("offers") or []
        if request.get("mulligan"):
            result = {"kind": "keep", "selected": [x["id"] for x in request["hand"]]}
        elif offers:
            # Preserve the exact client identity, including duplicate card IDs.
            pick = max(
                offers,
                key=lambda x: (
                    x["card"] not in missing,
                    self.checked.get(x["card"], {}).get("supported", False),
                    self.checked.get(x["card"], {}).get("known", False),
                ),
            )
            if len(offers) == 2 and {x["card"] for x in offers} == {
                "EDR_209a",
                "EDR_209b",
            }:
                # Cenarius chooses repeatedly. Re-evaluate the board each time.
                board = (request.get("own") or {}).get("board", [])
                others = sum(
                    x.get("id") != request.get("choiceSource")
                    and self.cards.get(x["card"], {}).get("type") == "MINION"
                    for x in board
                )
                wanted = "EDR_209b" if len(board) < 7 and others < 3 else "EDR_209a"
                pick = next(x for x in offers if x["card"] == wanted)
            result = {"kind": "choice", "selected": [pick["id"]]}
        else:
            allowed = request.get("allowed", [])
            enemy = request.get("enemy") or {}
            hero = (enemy.get("hero") or {}).get("id")
            opponents = {x["id"] for x in enemy.get("board", []) if x.get("id")}
            hand = {x["id"]: x["card"] for x in request.get("hand", [])}

            def priority(m):
                kind, src, target = m["kind"], m.get("source"), m.get("target")
                if kind == "attack" and hero and target == hero:
                    return 0
                if kind == "attack" and target in opponents:
                    return 1
                if kind == "play" and src in hand and hand[src] not in missing:
                    if (
                        not target
                        and self.cards.get(hand[src], {}).get("type") == "MINION"
                    ):
                        return 2
                    return 4
                if kind in ("activate", "power", "trade", "prepare", "forge"):
                    return 3
                if kind == "play" and src in hand:
                    return 5
                return 6 if kind == "end" else 7

            from src.historical_choices import choose

            best = preferred or choose(request, missing, self.cards)
            if best not in allowed:
                best = min(allowed, key=priority, default=None)
            if best is None or priority(best) == 7:
                from src.box_component_data import BoxDataUnavailable

                raise BoxDataUnavailable("component_option_mismatch")
            result = dict(best)
        record = {
            "turn": request.get("turn"),
            "cards": sorted(missing),
            "option": request.get("optionId"),
            "action": result,
        }
        if not self.report["fallbacks"] or self.report["fallbacks"][-1] != record:
            self.report["fallbacks"] = self.report["fallbacks"][-49:] + [record]
            self.save()
            LOG.debug(
                "规则决策，未覆盖卡牌 %s，选择 %s",
                sorted(missing),
                result,
            )
        return result
