"""Public Power.log suboptions, scoped to a single server options packet."""

import re

from src.box_component_data import BoxDataUnavailable

ENTITY = re.compile(r"\bid=(\d+)\b", re.IGNORECASE)
CARD = re.compile(r"\bcardId=(\w+)", re.IGNORECASE)


class BranchTargets:
    def __init__(self):
        self.packet = None
        self.source = self.branch = None
        self.entries = {}
        self.unaffordable = set()

    def read(self, text):
        text = text.strip()
        if text.startswith("id="):
            self.packet = int(text[3:]) if text[3:].isdigit() else None
            self.source = self.branch = None
            self.entries.clear()
            self.unaffordable.clear()
            return
        valid = "error=NONE" in text.split()
        match = ENTITY.search(text) if valid else None
        entity = match[1] if match else None
        if text.startswith("option "):
            if "error=REQ_ENOUGH_MANA" in text.split() and "type=POWER" in text.split():
                blocked = ENTITY.search(text)
                card = CARD.search(text)
                if blocked and card:
                    self.unaffordable.add((blocked[1], card[1]))
            self.source = entity
            self.branch = None
        elif text.startswith("subOption "):
            self.branch = None
            if entity and self.source:
                card = CARD.search(text)
                self.branch = []
                self.entries[self.source, entity] = (
                    card[1] if card else None,
                    self.branch,
                )
        elif (
            text.startswith("target ")
            and self.branch is not None
            and entity
            and entity not in self.branch
        ):
            self.branch.append(entity)

    def enrich(self, ui):
        if (
            not any(o.get("subs") for o in ui.get("options", []))
            and not self.unaffordable
        ):
            return ui
        options = []
        for main in ui["options"]:
            # Power.log omits the PowerKeyword. A separate rejected normal
            # play disambiguates a payable Prepare for the same hand entity.
            if (
                self.packet is not None
                and self.packet == ui.get("option_id")
                and main.get("type") == "POWER"
                and main.get("error") == "NONE"
                and main.get("keyword")
                in (
                    "",
                    None,
                    "INVALID",
                    "NONE",
                    "0",
                    "TAG_NOT_SET",
                    "POWER_KEYWORD_INVALID",
                )
                and not main.get("targets")
                and not main.get("subs")
                and (str(main.get("entity_id")), "JAIL_906") in self.unaffordable
            ):
                main = dict(main, prepare_hint="JAIL_906")
            if not main.get("subs") or main.get("error") != "NONE":
                options.append(main)
                continue
            subs = []
            for sub in main["subs"]:
                if sub.get("error") != "NONE" or "targets" in sub:
                    subs.append(sub)
                    continue
                key = str(main["entity_id"]), str(sub["entity_id"])
                if (
                    self.packet is None
                    or self.packet != ui.get("option_id")
                    or key not in self.entries
                ):
                    raise BoxDataUnavailable("component_option_mismatch")
                card, targets = self.entries[key]
                if card and sub.get("card_id") and card != sub["card_id"]:
                    raise BoxDataUnavailable("component_option_mismatch")
                subs.append(
                    dict(sub, card_id=card or sub.get("card_id"), targets=list(targets))
                )
            options.append(dict(main, subs=subs))
        return dict(ui, options=options)
