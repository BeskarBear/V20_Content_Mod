#!/usr/bin/env python3
"""
V20 content parser for Foundry VTT WoD system (v13+ compatible).

Pipeline order (most complex -> least complex):
1) Powers (disciplines/rituals/gifts/etc.)
2) Weapons/Armor
3) Features (merits/flaws/backgrounds)
4) Items (gear/treasure/fetishes)

This script currently implements a robust Power extractor and scaffolds
for the remaining stages so you can iterate on the most complex content first.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# Add ttrpg-parser-utils to path if not installed via pip.
_UTILS_DIR = Path(__file__).resolve().parent.parent.parent / "ttrpg-parser-utils"
if _UTILS_DIR.exists() and str(_UTILS_DIR) not in sys.path:
    sys.path.insert(0, str(_UTILS_DIR))

from ttrpg_parser import foundry_id, write_ndjson  # noqa: E402
from ttrpg_parser.text import PdfTextCache, is_noise_line as _is_noise_line_base, normalize_lines  # noqa: E402
from ttrpg_parser.parsing import is_heading, is_probable_name  # noqa: E402

DEFAULT_INPUT_DIR = "/media/seagate-hub/Ardagh/The Ultimate Trove - Books (W-X)/World of Darkness (WoD) [multi]/V20A"
DEFAULT_CORE_PDF = "WtWf-VtM20th (core book).pdf"
DEFAULT_OUT_DIR = "output"
DEFAULT_IMG_ITEM = "icons/svg/book.svg"
DEFAULT_IMG_MACRO = "icons/svg/dice-target.svg"

# Section mapping to help infer game/type/category from headings.
SECTION_MAP = {
    # Vampire
    "DISCIPLINE": {"game": "vampire", "type": "wod.types.disciplinepower"},
    "DISCIPLINES": {"game": "vampire", "type": "wod.types.disciplinepower"},
    "DISCIPLINE POWERS": {"game": "vampire", "type": "wod.types.disciplinepower"},
    "RITUAL": {"game": "vampire", "type": "wod.types.ritual"},
    "RITUALS": {"game": "vampire", "type": "wod.types.ritual"},
    "PATH": {"game": "vampire", "type": "wod.types.disciplinepathpower"},
    "PATHS": {"game": "vampire", "type": "wod.types.disciplinepathpower"},
    "COMBINATION": {"game": "vampire", "type": "wod.types.combination"},
    "COMBINATIONS": {"game": "vampire", "type": "wod.types.combination"},

    # Werewolf
    "GIFT": {"game": "werewolf", "type": "wod.types.gift"},
    "GIFTS": {"game": "werewolf", "type": "wod.types.gift"},
    "RITE": {"game": "werewolf", "type": "wod.types.rite"},
    "RITES": {"game": "werewolf", "type": "wod.types.rite"},

    # Mage
    "NUMINA": {"game": "mage", "type": "wod.types.numinapower"},

    # Changeling
    "ART": {"game": "changeling", "type": "wod.types.artpower"},
    "ARTS": {"game": "changeling", "type": "wod.types.artpower"},

    # Hunter
    "EDGE": {"game": "hunter", "type": "wod.types.edgepower"},
    "EDGES": {"game": "hunter", "type": "wod.types.edgepower"},

    # Demon
    "LORE": {"game": "demon", "type": "wod.types.lorepower"},
    "LORES": {"game": "demon", "type": "wod.types.lorepower"},

    # Wraith
    "ARCANOI": {"game": "wraith", "type": "wod.types.arcanoipower"},

    # Mummy
    "HEKAU": {"game": "mummy", "type": "wod.types.hekaupower"},

    # Orpheus
    "HORROR": {"game": "orpheus", "type": "wod.types.horror"},
    "HORRORS": {"game": "orpheus", "type": "wod.types.horror"},
}

ATTRIBUTE_MAP = {
    "strength": "strength",
    "dexterity": "dexterity",
    "stamina": "stamina",
    "charisma": "charisma",
    "manipulation": "manipulation",
    "appearance": "appearance",
    "perception": "perception",
    "intelligence": "intelligence",
    "wits": "wits",
    "composure": "composure",
    "resolve": "resolve",
}

ABILITY_MAP = {
    "alertness": "alertness",
    "art": "art",
    "athletics": "athletics",
    "awareness": "awareness",
    "brawl": "brawl",
    "dodge": "dodge",
    "empathy": "empathy",
    "expression": "expression",
    "intimidation": "intimidation",
    "intuition": "intuition",
    "kenning": "kenning",
    "leadership": "leadership",
    "persuasion": "persuasion",
    "primalurge": "primalurge",
    "streetwise": "streetwise",
    "subterfuge": "subterfuge",
    "animalken": "animalken",
    "animal ken": "animalken",
    "craft": "craft",
    "demolitions": "demolitions",
    "drive": "drive",
    "etiquette": "etiquette",
    "firearms": "firearms",
    "larceny": "larceny",
    "martial arts": "martialarts",
    "martialarts": "martialarts",
    "meditation": "meditation",
    "melee": "melee",
    "performance": "performance",
    "security": "security",
    "stealth": "stealth",
    "survival": "survival",
    "academics": "academics",
    "bureaucracy": "bureaucracy",
    "computer": "computer",
    "cosmology": "cosmology",
    "enigmas": "enigmas",
    "esoterica": "esoterica",
    "finance": "finance",
    "gremayre": "gremayre",
    "investigation": "investigation",
    "law": "law",
    "linguistics": "linguistics",
    "medicine": "medicine",
    "occult": "occult",
    "politics": "politics",
    "religion": "religion",
    "research": "research",
    "rituals": "rituals",
    "science": "science",
    "technology": "technology",
}

DICE_POOL_RE = re.compile(r"dice\s*pool\s*:\s*(.+)", re.IGNORECASE)
DIFF_RE = re.compile(r"diff(?:iculty)?\s*:?\s*(\d+)", re.IGNORECASE)
COST_RE = re.compile(r"cost\s*:?\s*(.+)", re.IGNORECASE)
DURATION_RE = re.compile(r"duration\s*:?\s*(.+)", re.IGNORECASE)
SYSTEM_RE = re.compile(r"system\s*:?\s*(.+)", re.IGNORECASE)
TYPE_RE = re.compile(r"type\s*:?\s*(.+)", re.IGNORECASE)
LEVEL_RE = re.compile(r"(level|rating)\s*:?\s*(\d+)", re.IGNORECASE)
BULLET_RE = re.compile(r"^(?P<prefix>[•*]+(?:\s+[•*]+)*)\s+(?P<name>.+)$")
ROLL_RE = re.compile(r"\broll(?:s|ing)?\b\s+([A-Za-z ]+\+\s*[A-Za-z ]+)", re.IGNORECASE)
POOL_INLINE_RE = re.compile(r"([A-Za-z ]+\+\s*[A-Za-z ]+)")
INT_RE = re.compile(r"^\d+$")
MERIT_FLAW_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<points>\d+)\s*pt\.?\s*(?P<kind>Merit|Flaw)\)", re.IGNORECASE)


@dataclass
class ParsedPower:
    name: str
    game: str
    category: str
    dice1: str
    dice2: str
    difficulty: int
    bonus: int
    description: str
    source: str
    level: Optional[int] = None
    cost: Optional[str] = None
    duration: Optional[str] = None


# WoD-specific book title patterns for noise filtering.
WOD_NOISE_PATTERNS = {
    "VAMPIRE THE MASQUERADE",
    "VAMPIRE: THE MASQUERADE",
    "ANARCHS UNBOUND",
    "RITES OF THE BLOOD",
    "GHOULS AND REVENANTS",
    "GHOULS & REVENANTS",
    "V20 COMPANION",
    "V20 DARK AGES",
    "LORE OF THE CLANS",
    "WORLD OF DARKNESS",
}


def is_noise_line(line: str) -> bool:
    """WoD-specific noise filter wrapping the shared utility."""
    return _is_noise_line_base(line, WOD_NOISE_PATTERNS)


def extract_dice_pool(text: str) -> Tuple[str, str]:
    # Try to parse "Attribute + Ability" from dice pool text.
    raw = text.strip()
    # Remove parentheses or extra notes.
    raw = re.split(r"[\(\[]", raw)[0].strip()
    raw = re.split(r"\bif\b|\bwhen\b|\bwhile\b", raw, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    # Common separators: "+", "and", "/"
    parts = re.split(r"\s*\+\s*|\s+and\s+|\s*/\s*", raw, flags=re.IGNORECASE)
    parts = [p.strip().lower() for p in parts if p.strip()]
    if len(parts) >= 2:
        dice1 = ATTRIBUTE_MAP.get(parts[0], parts[0])
        dice2 = ABILITY_MAP.get(parts[1], parts[1])
        return dice1, dice2
    # Fallback: custom dice pool
    return "custom", "custom"


def is_probable_power_name(name: str) -> bool:
    """WoD power name validation (extends shared is_probable_name with WoD-specific checks)."""
    if not name:
        return False
    if "[" in name or "]" in name:
        return False
    if "—" in name or "–" in name:
        return False
    if ":" in name:
        return False
    return is_probable_name(name, max_words=7, max_length=60)


def find_dice_pool_in_text(text: str) -> Tuple[str, str]:
    candidates = []
    roll_match = ROLL_RE.search(text)
    if roll_match:
        candidates.append(roll_match.group(1))
    for match in POOL_INLINE_RE.finditer(text):
        candidates.append(match.group(1))

    for cand in candidates:
        dice1, dice2 = extract_dice_pool(cand)
        if dice1 != "custom" and dice2 != "custom":
            return dice1, dice2
    return "custom", "custom"


def build_power_item(power: ParsedPower) -> Dict:
    system = {}
    system.update(build_item_settings())
    system.update(build_item_base(power.description, power.source))
    system.update({
        # feature template fields
        "type": power.category,
        "level": str(power.level) if power.level is not None else "0",
        "value": power.level if power.level is not None else 0,
        "max": 10,
        # power template fields
        "category": power.category,
        "dice1": power.dice1,
        "dice2": power.dice2,
        "secondaryabilityid": "",
        "bonus": power.bonus,
        "difficulty": power.difficulty,
        "isrollable": True,
        "spendwillpower": False,
        "spendrage": False,
        "spendgnosis": False,
        "spendblood": False,
        "spendglamour": False,
        # power-specific fields
        "game": power.game,
        "arttype": "",
        "charmtype": "",
        "cost": power.cost or "",
        "duration": power.duration or "",
    })

    return {
        "_id": foundry_id(),
        "name": power.name,
        "type": "Power",
        "img": DEFAULT_IMG_ITEM,
        "system": system,
        "effects": [],
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def build_macro_item(power: ParsedPower) -> Dict:
    command = f"""(async () => {{
  const actor = canvas.tokens.controlled[0]?.actor ?? game.user.character;
  if (!actor) {{
    return ui.notifications.warn("Select a token or assign a character.");
  }}
  const itemName = {json.dumps(power.name)};
  const item = actor.items.find(i => i.name === itemName);
  if (!item) {{
    return ui.notifications.warn(`Item not found: ${{itemName}}`);
  }}
  const dataset = {{ rollitem: "true", itemid: item.id, object: {json.dumps(power.category)} }};
  const event = {{ preventDefault: () => {{}}, currentTarget: {{ dataset }} }};
  let ActionHelper;
  try {{
    ({{ default: ActionHelper }} = await import("systems/worldofdarkness/module/scripts/action-helpers.js"));
  }} catch (err) {{
    console.error(err);
    return ui.notifications.error("Failed to load WoD ActionHelper.");
  }}
  return ActionHelper.RollDialog(event, actor);
}})();"""

    return {
        "_id": foundry_id(),
        "name": f"{power.name} (Roll)",
        "type": "script",
        "scope": "global",
        "img": DEFAULT_IMG_MACRO,
        "command": command,
        "flags": {},
        "folder": None,
        "sort": 0,
    }


class PowerExtractor:
    def __init__(self, source_name: str) -> None:
        self.source_name = source_name

    def extract(self, lines: List[str]) -> List[ParsedPower]:
        powers: List[ParsedPower] = []
        current_section: Optional[Dict[str, str]] = None
        current_subsection: Optional[str] = None
        awaiting_subsection = False
        require_subsection = False
        current_chapter = ""
        current_chapter_num = 0
        power_chapter_keywords = {
            "DISCIPLINES", "RITUALS", "POWERS", "GIFTS", "RITES",
            "COMBINATION", "PATHS", "THAUMATURGY", "NECROMANCY",
            "ANARCH", "BLOOD SORCERY",
        }
        chapter_order = {
            "ONE": 1,
            "TWO": 2,
            "THREE": 3,
            "FOUR": 4,
            "FIVE": 5,
            "SIX": 6,
            "SEVEN": 7,
            "EIGHT": 8,
            "NINE": 9,
            "TEN": 10,
        }

        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.upper().startswith("CHAPTER") and len(line) <= 40:
                parts = line.upper().replace(":", " ").split()
                if len(parts) >= 2:
                    chap_word = parts[1]
                    chap_num = chapter_order.get(chap_word, 0)
                    current_chapter_num = chap_num
                    current_chapter = line.upper()
            if is_noise_line(line):
                i += 1
                continue

            if is_heading(line):
                section = SECTION_MAP.get(line.upper())
                if section:
                    current_section = section
                    current_subsection = None
                    awaiting_subsection = False
                    require_subsection = False
                    i += 1
                    continue
                if current_section and line.isupper() and SECTION_MAP.get(line.upper()) is None:
                    # New chapter/major heading, reset context.
                    current_section = None
                    current_subsection = None
                    awaiting_subsection = False
                    require_subsection = False

            # Power blocks are usually bulleted by level (•, ••, •••).
            bullet_match = BULLET_RE.match(line)
            if bullet_match:
                if current_section is None:
                    i += 1
                    continue
                if current_chapter and power_chapter_keywords and not any(k in current_chapter for k in power_chapter_keywords):
                    i += 1
                    continue
                block_lines = [line]
                j = i + 1
                while j < len(lines):
                    candidate = lines[j].strip()
                    if is_noise_line(candidate):
                        j += 1
                        continue
                    if BULLET_RE.match(candidate):
                        break
                    # Stop if a new section header appears.
                    if is_heading(candidate) and SECTION_MAP.get(candidate.upper()):
                        break
                    block_lines.append(candidate)
                    j += 1

                parsed = self._parse_block(block_lines, current_section, current_subsection)
                if parsed:
                    powers.append(parsed)
                    i = j
                    continue

            i += 1

        return powers

    def _parse_block(
        self,
        block: List[str],
        section: Optional[Dict[str, str]],
        subsection: Optional[str],
    ) -> Optional[ParsedPower]:
        name_line = block[0].strip()
        bullet_match = BULLET_RE.match(name_line)
        if not bullet_match:
            return None
        name = bullet_match.group("name").strip()
        bullet_groups = [g for g in bullet_match.group("prefix").split() if g]
        level = max(len(g) for g in bullet_groups) if bullet_groups else 0
        if not is_probable_power_name(name):
            return None
        dice1 = "custom"
        dice2 = "custom"
        difficulty = 6
        bonus = 0
        cost = None
        duration = None
        category = section["type"] if section else "wod.types.power"
        game = section["game"] if section else ""

        description_parts: List[str] = []
        has_system_marker = False

        for line in block[1:]:
            if not line:
                continue
            if is_noise_line(line):
                continue
            if DICE_POOL_RE.search(line):
                match = DICE_POOL_RE.search(line)
                if match:
                    dice1, dice2 = extract_dice_pool(match.group(1))
                    if dice1 == "custom" or dice2 == "custom":
                        dice1, dice2 = find_dice_pool_in_text(match.group(1))
                continue
            if DIFF_RE.search(line):
                match = DIFF_RE.search(line)
                if match:
                    difficulty = int(match.group(1))
                continue
            if LEVEL_RE.search(line):
                match = LEVEL_RE.search(line)
                if match:
                    level = int(match.group(2))
                continue
            if COST_RE.search(line):
                match = COST_RE.search(line)
                if match:
                    cost = match.group(1).strip()
                continue
            if DURATION_RE.search(line):
                match = DURATION_RE.search(line)
                if match:
                    duration = match.group(1).strip()
                continue
            if TYPE_RE.search(line) and section is None:
                # When no section context, try to infer type.
                match = TYPE_RE.search(line)
                if match:
                    type_value = match.group(1).strip().upper()
                    inferred = SECTION_MAP.get(type_value)
                    if inferred:
                        category = inferred["type"]
                        game = inferred["game"]
                continue
            if SYSTEM_RE.search(line):
                match = SYSTEM_RE.search(line)
                has_system_marker = True
                if match and (dice1 == "custom" or dice2 == "custom"):
                    dice1, dice2 = find_dice_pool_in_text(match.group(1))

            description_parts.append(line)

        if not name or not description_parts or not has_system_marker:
            return None

        description = "\n".join(description_parts).strip()
        source = self.source_name
        if subsection:
            source = f"{source} | {subsection}"

        return ParsedPower(
            name=name,
            game=game,
            category=category,
            dice1=dice1,
            dice2=dice2,
            difficulty=difficulty,
            bonus=bonus,
            description=description,
            source=source,
            level=level,
            cost=cost,
            duration=duration,
        )


class ExtractorPipeline:
    def __init__(self, source_name: str) -> None:
        self.source_name = source_name
        self.power_extractor = PowerExtractor(source_name)

    def run(self, lines: List[str]) -> Dict[str, List[Dict]]:
        # Most complex -> least complex
        powers = self.power_extractor.extract(lines)

        items = [build_power_item(p) for p in powers]
        macros = [build_macro_item(p) for p in powers]
        ritual_powers = [p for p in powers if p.category == "wod.types.ritual"]
        ritual_items = [build_power_item(p) for p in ritual_powers]
        ritual_macros = [build_macro_item(p) for p in ritual_powers]

        if not ritual_items:
            ritual_items = extract_freeform_rituals(lines, self.source_name)
            ritual_macros = [build_macro_item(ParsedPower(
                name=item["name"],
                game=item["system"].get("game", "vampire"),
                category=item["system"].get("category", "wod.types.ritual"),
                dice1=item["system"].get("dice1", "custom"),
                dice2=item["system"].get("dice2", "custom"),
                difficulty=item["system"].get("difficulty", 6),
                bonus=item["system"].get("bonus", 0),
                description=item["system"].get("description", ""),
                source=item["system"].get("details", self.source_name),
            )) for item in ritual_items]

        armor_items, melee_items, melee_macros = extract_armor_and_melee(lines)
        ranged_items, ranged_macros = extract_ranged(lines)
        feature_items = extract_merits_flaws(lines)
        background_items = extract_backgrounds(lines)
        bloodline_items = extract_bloodlines(lines)
        secondary_items = extract_secondary_abilities(lines)

        return {
            "powers": items,
            "macros": macros,
            "rituals": ritual_items,
            "ritual_macros": ritual_macros,
            "armor": armor_items,
            "melee": melee_items,
            "melee_macros": melee_macros,
            "ranged": ranged_items,
            "ranged_macros": ranged_macros,
            "features": feature_items,
            "backgrounds": background_items,
            "bloodlines": bloodline_items,
            "secondary_abilities": secondary_items,
        }


def build_item_settings() -> Dict:
    return {
        "iscreated": False,
        "isactive": False,
        "isvisible": True,
        "isremovable": False,
        "version": "",
        "parentid": "",
    }


def build_item_base(description: str, details: str) -> Dict:
    return {
        "worldanvil": "",
        "reference": "",
        "description": description,
        "details": details,
        "property": [],
        "bonuslist": [],
    }


def build_item_object(isweapon: bool = False) -> Dict:
    return {
        "container": {"value": 0, "max": 0},
        "isequipped": False,
        "ismagical": False,
        "isweapon": isweapon,
        "iscontainer": False,
        "era": "wod.era.modern",
    }


def build_feature_item(name: str, kind: str, points: int, description: str, source: str) -> Dict:
    system = {}
    system.update(build_item_settings())
    system.update(build_item_base(description, source))
    system.update({
        # feature template fields
        "type": kind,
        "level": str(points),
        "value": points,
        "max": 7,
        # Feature-specific
        "isrollable": False,
    })

    return {
        "_id": foundry_id(),
        "name": name,
        "type": "Feature",
        "img": DEFAULT_IMG_ITEM,
        "system": system,
        "effects": [],
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def build_armor_item(name: str, rating: int, penalty: int, source: str) -> Dict:
    system = {}
    system.update(build_item_settings())
    system.update(build_item_base(f"{name} (Armor)", source))
    system.update(build_item_object(False))
    system.update({
        "soak": {
            "bashing": rating,
            "lethal": rating,
            "aggravated": rating,
            "chimerical": {"bashing": 0, "lethal": 0, "aggravated": 0},
        },
        "dexpenalty": penalty,
        "forms": {
            "hashomid": True,
            "hasglabro": False,
            "hascrinos": False,
            "hashispo": False,
            "haslupus": False,
        },
    })

    return {
        "_id": foundry_id(),
        "name": name,
        "type": "Armor",
        "img": DEFAULT_IMG_ITEM,
        "system": system,
        "effects": [],
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def build_melee_item(name: str, damage_bonus: int, damage_type: str, conceal: str, source: str) -> Dict:
    system = {}
    system.update(build_item_settings())
    system.update(build_item_base(f"{name} (Melee)", source))
    system.update(build_item_object(True))
    system.update({
        "attack": {
            "attribute": "dexterity",
            "ability": "melee",
            "secondaryabilityid": "",
            "accuracy": 0,
            "isrollable": True,
        },
        "damage": {
            "attribute": "strength",
            "bonus": damage_bonus,
            "type": damage_type,
            "isrollable": True,
        },
        "difficulty": 6,
        "minstrength": 0,
        "piercing": 0,
        "conceal": conceal,
        "istwohanded": False,
        "isnatural": False,
    })

    return {
        "_id": foundry_id(),
        "name": name,
        "type": "Melee Weapon",
        "img": DEFAULT_IMG_ITEM,
        "system": system,
        "effects": [],
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def build_melee_macro(item_name: str) -> Dict:
    command = f"""(async () => {{
  const actor = canvas.tokens.controlled[0]?.actor ?? game.user.character;
  if (!actor) {{
    return ui.notifications.warn("Select a token or assign a character.");
  }}
  const itemName = {json.dumps(item_name)};
  const item = actor.items.find(i => i.name === itemName);
  if (!item) {{
    return ui.notifications.warn(`Item not found: ${{itemName}}`);
  }}
  const dataset = {{ rollitem: "true", itemid: item.id, object: "Melee" }};
  const event = {{ preventDefault: () => {{}}, currentTarget: {{ dataset }} }};
  let ActionHelper;
  try {{
    ({{ default: ActionHelper }} = await import("systems/worldofdarkness/module/scripts/action-helpers.js"));
  }} catch (err) {{
    console.error(err);
    return ui.notifications.error("Failed to load WoD ActionHelper.");
  }}
  return ActionHelper.RollDialog(event, actor);
}})();"""

    return {
        "_id": foundry_id(),
        "name": f"{item_name} (Attack)",
        "type": "script",
        "scope": "global",
        "img": DEFAULT_IMG_MACRO,
        "command": command,
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def build_ranged_item(
    name: str,
    damage: int,
    range_val: int,
    rate: int,
    capacity: int,
    conceal: str,
    source: str,
) -> Dict:
    system = {}
    system.update(build_item_settings())
    system.update(build_item_base(f"{name} (Ranged)", source))
    system.update(build_item_object(True))
    system.update({
        "attack": {
            "attribute": "dexterity",
            "ability": "firearms",
            "secondaryabilityid": "",
            "accuracy": 0,
            "isrollable": True,
        },
        "damage": {
            "attribute": "",
            "bonus": damage,
            "type": "lethal",
            "isrollable": True,
        },
        "difficulty": 6,
        "minstrength": 0,
        "piercing": 0,
        "conceal": conceal,
        "istwohanded": False,
        "range": range_val,
        "rate": rate,
        "mode": {
            "hasreload": False,
            "hasburst": False,
            "hasfullauto": False,
            "hasspray": False,
        },
        "clip": {
            "value": capacity,
            "max": capacity,
        },
    })

    return {
        "_id": foundry_id(),
        "name": name,
        "type": "Ranged Weapon",
        "img": DEFAULT_IMG_ITEM,
        "system": system,
        "effects": [],
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def build_ranged_macro(item_name: str) -> Dict:
    command = f"""(async () => {{
  const actor = canvas.tokens.controlled[0]?.actor ?? game.user.character;
  if (!actor) {{
    return ui.notifications.warn("Select a token or assign a character.");
  }}
  const itemName = {json.dumps(item_name)};
  const item = actor.items.find(i => i.name === itemName);
  if (!item) {{
    return ui.notifications.warn(`Item not found: ${{itemName}}`);
  }}
  const dataset = {{ rollitem: "true", itemid: item.id, object: "Ranged" }};
  const event = {{ preventDefault: () => {{}}, currentTarget: {{ dataset }} }};
  let ActionHelper;
  try {{
    ({{ default: ActionHelper }} = await import("systems/worldofdarkness/module/scripts/action-helpers.js"));
  }} catch (err) {{
    console.error(err);
    return ui.notifications.error("Failed to load WoD ActionHelper.");
  }}
  return ActionHelper.RollDialog(event, actor);
}})();"""

    return {
        "_id": foundry_id(),
        "name": f"{item_name} (Attack)",
        "type": "script",
        "scope": "global",
        "img": DEFAULT_IMG_MACRO,
        "command": command,
        "flags": {},
        "folder": None,
        "sort": 0,
    }


def extract_armor_and_melee(lines: List[str]) -> Tuple[List[Dict], List[Dict], List[Dict]]:
    armor_items: List[Dict] = []
    melee_items: List[Dict] = []
    melee_macros: List[Dict] = []

    # Armor Chart parsing
    for i, line in enumerate(lines):
        if line.strip() == "Armor Chart":
            j = i + 1
            current_class = None
            buffer: List[str] = []
            while j < len(lines):
                raw = lines[j].strip()
                if not raw:
                    j += 1
                    continue
                if raw in {"Weapon", "Ranged Weapons Chart"} or raw.startswith("CHAPTER"):
                    break
                if raw.startswith("Class "):
                    if current_class and buffer:
                        entry = _parse_armor_entry(current_class, buffer)
                        if entry:
                            armor_items.append(entry)
                    current_class = raw
                    buffer = []
                else:
                    buffer.append(raw)
                j += 1

            if current_class and buffer:
                entry = _parse_armor_entry(current_class, buffer)
                if entry:
                    armor_items.append(entry)
            break

    # Melee weapon chart parsing (simple list)
    for i, line in enumerate(lines):
        if line.strip() == "Weapon":
            header = lines[i + 1 : i + 10]
            if not any(h.strip() == "Damage" for h in header) or not any(h.strip() == "Conceal" for h in header):
                continue
            j = i + 1
            entries: List[str] = []
            while j < len(lines):
                raw = lines[j].strip()
                if not raw:
                    j += 1
                    continue
                if raw.startswith("CHAPTER") or raw.endswith("Weapons Chart") or raw == "Ranged Weapons Chart":
                    break
                if raw.startswith("+") or raw.startswith("*") or "Denotes" in raw or "paralyze" in raw:
                    j += 1
                    continue
                entries.append(raw)
                j += 1

            # Skip headers if present
            entries = [e for e in entries if e not in {"Weapon", "Damage", "Conceal"}]
            k = 0
            while k + 2 < len(entries):
                name = entries[k]
                dmg = entries[k + 1]
                conceal = entries[k + 2]
                k += 3
                bonus = _parse_damage_bonus(dmg)
                if bonus is None:
                    continue
                damage_type = "bashing" if name.endswith("+") else "lethal"
                clean_name = name.replace("+", "").replace("*", "").strip()
                item = build_melee_item(clean_name, bonus, damage_type, conceal, "WtWf-VtM20th (core book)")
                melee_items.append(item)
                melee_macros.append(build_melee_macro(item["name"]))
            break

    return armor_items, melee_items, melee_macros


def extract_ranged(lines: List[str]) -> Tuple[List[Dict], List[Dict]]:
    ranged_items: List[Dict] = []
    ranged_macros: List[Dict] = []

    start = None
    for i, line in enumerate(lines):
        if line.strip() == "Ranged Weapons Chart":
            start = i
            break
    if start is None:
        return ranged_items, ranged_macros

    # Collect row tokens
    end = None
    for i in range(start, len(lines)):
        if lines[i].strip().lower() == "example":
            end = i
            break
    if end is None:
        return ranged_items, ranged_macros

    body = [l.strip() for l in lines[start + 1 : end] if l.strip()]
    body = [l for l in body if l not in {"Type", "Damage", "Range", "Rate", "Capacity", "Conceal"}]

    rows = []
    for i in range(0, len(body), 5):
        chunk = body[i : i + 5]
        if len(chunk) < 5:
            break
        rows.append(chunk)

    # Extract names from Example block
    names: List[str] = []
    for j in range(end + 1, len(lines)):
        raw = lines[j].strip()
        if not raw:
            continue
        if raw.startswith("CHAPTER"):
            break
        if "(" not in raw:
            names.append(raw.replace("*", "").strip())

    for idx, row in enumerate(rows):
        damage_s, range_s, rate_s, cap_s, conceal = row
        try:
            damage = int(damage_s)
            range_val = int(range_s)
            rate = int(rate_s)
        except ValueError:
            continue
        capacity = _parse_capacity(cap_s)
        name = names[idx] if idx < len(names) else f"Ranged Weapon {idx + 1}"
        item = build_ranged_item(name, damage, range_val, rate, capacity, conceal, "WtWf-VtM20th (core book)")
        ranged_items.append(item)
        ranged_macros.append(build_ranged_macro(item["name"]))

    return ranged_items, ranged_macros


def extract_merits_flaws(lines: List[str]) -> List[Dict]:
    features: List[Dict] = []
    in_section = False
    current_name = None
    current_kind = None
    current_points = None
    buffer: List[str] = []
    source = "WtWf-VtM20th (core book) | Merits and Flaws"

    for line in lines:
        text = line.strip()
        if not text:
            continue
        if text == "Merits and Flaws":
            in_section = True
            continue
        if not in_section:
            continue
        if text.isupper() and len(text) <= 20:
            # category heading (Physical, Mental, Social, Supernatural)
            continue

        match = MERIT_FLAW_RE.match(text)
        if match:
            if current_name and current_kind and current_points is not None and buffer:
                description = "\n".join(buffer).strip()
                features.append(build_feature_item(current_name, current_kind, current_points, description, source))
            current_name = match.group("name").strip()
            current_points = int(match.group("points"))
            kind = match.group("kind").lower()
            current_kind = "wod.types.merit" if kind == "merit" else "wod.types.flaw"
            buffer = []
            continue

        if current_name:
            buffer.append(text)

    if current_name and current_kind and current_points is not None and buffer:
        description = "\n".join(buffer).strip()
        features.append(build_feature_item(current_name, current_kind, current_points, description, source))

    return features


def extract_backgrounds(lines: List[str]) -> List[Dict]:
    features: List[Dict] = []
    in_section = False
    source = "WtWf-VtM20th (core book) | Backgrounds"
    heading_re = re.compile(r"^[A-Z][A-Za-z' -]+$")
    background_names = {
        "Allies",
        "Alternate Identity",
        "Black Hand Membership",
        "Contacts",
        "Domain",
        "Fame",
        "Generation",
        "Haven",
        "Herd",
        "Influence",
        "Mentor",
        "Resources",
        "Retainers",
        "Status",
    }

    i = 0
    while i < len(lines):
        text = lines[i].strip()
        if text == "Backgrounds" and i + 1 < len(lines):
            nxt = lines[i + 1].strip()
            if nxt.startswith("Backgrounds describe advantages"):
                in_section = True
                i += 1
                continue
        if not in_section:
            i += 1
            continue
        if text in {"Pooling Backgrounds", "Merits and Flaws"} or text.startswith("CHAPTER FOUR"):
            break

        if text in background_names:
            if i == 0:
                i += 1
                continue
            lookahead = lines[i + 1 : i + 120]
            if not any(l.strip().startswith("•") for l in lookahead):
                i += 1
                continue

            name = text
            buffer: List[str] = []
            j = i + 1
            while j < len(lines):
                line = lines[j].strip()
                if not line:
                    j += 1
                    continue
                if line in {"Pooling Backgrounds", "Merits and Flaws"} or line.startswith("CHAPTER FOUR"):
                    break
                if line in background_names and line != name:
                    break
                buffer.append(line)
                j += 1

            description = "\n".join(buffer).strip()
            features.append(build_feature_item(name, "wod.types.background", 0, description, source))
            i = j
            continue

        i += 1

    # Post-fix for Fame/Generation layout issue in pdf text
    fame = next((f for f in features if f["name"] == "Fame"), None)
    generation = next((f for f in features if f["name"] == "Generation"), None)
    if fame and generation and not fame["system"]["description"]:
        gen_lines = generation["system"]["description"].splitlines()
        first_bullet = next((idx for idx, l in enumerate(gen_lines) if l.strip().startswith("•")), None)
        if first_bullet is not None and first_bullet > 0:
            fame_desc = "\n".join(gen_lines[:first_bullet]).strip()
            gen_desc = "\n".join(gen_lines[first_bullet:]).strip()
            if fame_desc:
                fame["system"]["description"] = fame_desc
                generation["system"]["description"] = gen_desc

    return features


def extract_bloodlines(lines: List[str]) -> List[Dict]:
    features: List[Dict] = []
    source = "WtWf-VtM20th (core book) | Bloodlines"
    core_clan_desc = extract_core_clans(lines)
    start = None
    for i, line in enumerate(lines):
        if line.strip() == "CHAPTER TEN: BLOODLINES":
            start = i
            break
    if start is None:
        return features

    markers = {
        "Nickname:",
        "Sect:",
        "Appearance:",
        "Haven:",
        "Background:",
        "Character Creation:",
        "Clan Disciplines:",
        "Weakness:",
        "Organization:",
        "Quote:",
    }
    ignore_titles = {
        "Bloodlines",
        "Playing Bloodlines",
        "History and Vampires",
        "Stereotypes",
        "The View From Without",
        "Quote",
        "Other Bloodlines",
        "Revenant Families",
        "Vozhd",
    }

    def is_candidate(idx: int, text: str) -> bool:
        if not text or text.isupper() or len(text) > 40 or not text[0].isupper():
            return False
        if text.endswith(":") or text.endswith(".") or ":" in text:
            return False
        if text in ignore_titles:
            return False
        if text.startswith(("Some ", "Regardless", "Variations", "Canonical")):
            return False
        if any(k in text for k in ("Antitribu", "Developments")):
            return False
        words = text.split()
        if len(words) > 3:
            return False
        for w in words:
            if w.lower() in {"of", "the", "and", "a", "an"}:
                continue
            if not w[0].isupper():
                return False
        if idx > 0 and lines[idx - 1].strip() != "":
            return False
        look = lines[idx + 1 : idx + 120]
        marker_hits = 0
        for l in look:
            s = l.strip()
            if s.startswith(("Nickname:", "Clan Disciplines:", "Weakness:")):
                marker_hits += 1
        return marker_hits >= 2

    i = start + 1
    while i < len(lines):
        text = lines[i].strip()
        if text.startswith("CHAPTER ELEVEN") or text in {"APPENDIX", "Appendix"}:
            break
        if is_candidate(i, text):
            name = text
            buffer: List[str] = []
            j = i + 1
            while j < len(lines):
                line = lines[j].strip()
                if line.startswith("CHAPTER ELEVEN") or line in {"APPENDIX", "Appendix"}:
                    break
                if is_candidate(j, line) and j > i + 5:
                    break
                buffer.append(line)
                j += 1

            description = "\n".join(buffer).strip()
            features.append(build_feature_item(name, "wod.types.othertraits", 0, description, source))
            i = j
            continue
        i += 1

    # De-duplicate by name (keep first)
    deduped = {}
    for f in features:
        if f["name"] not in deduped:
            deduped[f["name"]] = f
    # Force-include core clans if missing
    core_clans = [
        "Assamite",
        "Brujah",
        "Giovanni",
        "Nosferatu",
        "Toreador",
        "Ventrue",
    ]
    for name in core_clans:
        if name in deduped:
            if "Forced include" in deduped[name]["system"]["description"] and name in core_clan_desc:
                deduped[name]["system"]["description"] = core_clan_desc[name]
            continue
        if name in core_clan_desc:
            deduped[name] = build_feature_item(
                name,
                "wod.types.othertraits",
                0,
                core_clan_desc[name],
                "WtWf-VtM20th (core book) | Clans",
            )
        else:
            deduped[name] = build_feature_item(
                name,
                "wod.types.othertraits",
                0,
                "Forced include: core clan (no description extracted).",
                source,
            )
    return list(deduped.values())


def extract_core_clans(lines: List[str]) -> Dict[str, str]:
    core_clans = [
        "Assamite",
        "Brujah",
        "Giovanni",
        "Nosferatu",
        "Toreador",
        "Ventrue",
    ]
    descs: Dict[str, str] = {}
    start = None
    for i, line in enumerate(lines):
        if line.strip() == "CHAPTER TWO: SECTS AND CLANS":
            start = i
            break
    if start is None:
        return descs

    nickname_map = {
        "assassins": "Assamite",
        "rabble": "Brujah",
        "family": "Giovanni",
        "sewer rats": "Nosferatu",
        "roses": "Toreador",
        "blue bloods": "Ventrue",
        "degenerates": "Toreador",
        "necromancers": "Giovanni",
    }

    end = None
    for i in range(start + 1, len(lines)):
        if lines[i].strip().startswith("CHAPTER THREE"):
            end = i
            break
    if end is None:
        end = len(lines)

    i = start + 1
    while i < end:
        text = lines[i].strip()
        if text.startswith("Nickname:"):
            lower = text.lower()
            clan_name = None
            for nick, clan in nickname_map.items():
                if nick in lower:
                    clan_name = clan
                    break
            if clan_name and clan_name not in descs:
                # Back up to previous blank line to start the block
                s = i - 1
                while s > start and lines[s].strip() != "":
                    s -= 1
                s += 1
                # End at next stereotype/view section or chapter header
                e = i + 1
                while e < end:
                    line = lines[e].strip()
                    if line in {"Stereotypes", "The View From Without", "Quote:"}:
                        break
                    if line.startswith("CHAPTER TWO: SECTS AND CLANS"):
                        break
                    e += 1
                description = "\n".join(l.strip() for l in lines[s:e] if l.strip()).strip()
                if description:
                    descs[clan_name] = description
            i += 1
            continue
        i += 1

    return descs


def extract_secondary_abilities(lines: List[str]) -> List[Dict]:
    traits: List[Dict] = []
    in_section = False
    current_category = ""
    category_map = {
        "Talents": "wod.types.talentsecondability",
        "Skills": "wod.types.skillsecondability",
        "Knowledges": "wod.types.knowledgesecondability",
    }
    source = "WtWf-VtM20th (core book) | Secondary Abilities"

    i = 0
    while i < len(lines):
        text = lines[i].strip()
        if text == "Secondary Abilities":
            in_section = True
            i += 1
            continue
        if not in_section:
            i += 1
            continue
        if text.startswith("CHAPTER FOUR"):
            break

        if text in category_map:
            current_category = category_map[text]
            i += 1
            continue

        if current_category and text and not text.isupper() and len(text) <= 40 and text[0].isupper():
            name = text
            buffer: List[str] = []
            j = i + 1
            while j < len(lines):
                line = lines[j].strip()
                if not line:
                    j += 1
                    continue
                if line.startswith("CHAPTER FOUR") or line in category_map or line == "Secondary Abilities":
                    break
                if line and line[0].isupper() and len(line) <= 40 and line in category_map:
                    break
                if line and line[0].isupper() and len(line) <= 40 and line != name and line.isalpha():
                    # probable next heading
                    break
                buffer.append(line)
                j += 1

            description = "\n".join(buffer).strip()
            system = {}
            system.update(build_item_settings())
            system.update(build_item_base(description, source))
            system.update({
                # feature template fields
                "type": current_category,
                "level": "0",
                "value": 0,
                "max": 5,
                # trait-specific fields
                "label": name,
                "speciality": "",
                "dice1": "",
                "dice2": "",
                "bonus": 0,
                "difficulty": 6,
                "ismeleeweapon": False,
                "israngedeweapon": False,
                "ispower": False,
                "isrollable": False,
                "isfavorited": False,
            })
            traits.append({
                "_id": foundry_id(),
                "name": name,
                "type": "Trait",
                "img": DEFAULT_IMG_ITEM,
                "system": system,
                "effects": [],
                "flags": {},
                "folder": None,
                "sort": 0,
            })
            i = j
            continue

        i += 1

    return traits


LEVEL_SECTION_RE = re.compile(
    r"Level\s+(One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten)\s+Rituals?",
    re.IGNORECASE,
)
LEVEL_WORD_MAP = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def _is_ritual_heading(text: str) -> bool:
    """Check if a line is a plausible ritual name (delegates to shared is_probable_name)."""
    return is_probable_name(text, max_words=7, max_length=50)


def extract_freeform_rituals(lines: List[str], source_name: str) -> List[Dict]:
    items: List[Dict] = []
    ignore = {
        "RITES OF THE BLOOD",
        "Rites of the Blood",
        "Rituals",
        "Level One Rituals",
        "Level Two Rituals",
        "Level Three Rituals",
        "Level Four Rituals",
        "Level Five Rituals",
        "Thaumaturgy Rituals",
        "Anarch Rituals",
        "New Necromancy Rituals",
        "Ritual Construction",
        "Old Skool Rituals",
        "New Age Rituals",
        "New Rituals",
    }

    # Track current ritual level from section headers
    current_level: Optional[int] = None

    # collect candidate headings
    candidates = []
    for i, line in enumerate(lines):
        text = line.strip()
        if not text or text in ignore:
            # Check if this is a level section header before skipping
            level_match = LEVEL_SECTION_RE.match(text)
            if level_match:
                current_level = LEVEL_WORD_MAP.get(level_match.group(1).lower(), None)
            continue
        if not _is_ritual_heading(text):
            continue
        candidates.append((i, text, current_level))

    # Map heading -> block with System line
    for idx, (i, name, level) in enumerate(candidates):
        end = candidates[idx + 1][0] if idx + 1 < len(candidates) else len(lines)
        block = lines[i + 1 : end]
        if not any("System:" in l for l in block):
            continue
        # Filter noise from description
        desc_lines = [l.strip() for l in block if l.strip() and not is_noise_line(l.strip())]
        description = "\n".join(desc_lines).strip()
        if not description:
            continue

        # Try to extract dice pool from System: text
        dice1, dice2 = "custom", "custom"
        for l in desc_lines:
            if "System:" in l:
                dice1, dice2 = find_dice_pool_in_text(l)
                if dice1 != "custom":
                    break
        if dice1 == "custom":
            full_text = " ".join(desc_lines)
            dice1, dice2 = find_dice_pool_in_text(full_text)

        # Try to extract difficulty
        difficulty = 6
        for l in desc_lines:
            diff_match = DIFF_RE.search(l)
            if diff_match:
                difficulty = int(diff_match.group(1))
                break

        power = ParsedPower(
            name=name,
            game="vampire",
            category="wod.types.ritual",
            dice1=dice1,
            dice2=dice2,
            difficulty=difficulty,
            bonus=0,
            description=description,
            source=source_name,
            level=level,
        )
        items.append(build_power_item(power))

    return items


def _parse_armor_entry(class_name: str, buffer: List[str]) -> Optional[Dict]:
    rating = None
    penalty = None
    label = None
    for token in buffer:
        if token.startswith("(") and token.endswith(")"):
            label = token.strip("()")
        elif INT_RE.match(token):
            if rating is None:
                rating = int(token)
            elif penalty is None:
                penalty = int(token)
    if rating is None or penalty is None:
        return None
    name = class_name
    if label:
        name = f"{class_name} ({label})"
    return build_armor_item(name, rating, penalty, "WtWf-VtM20th (core book)")


def _parse_damage_bonus(text: str) -> Optional[int]:
    match = re.search(r"strength\s*\+\s*(\d+)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    match = re.search(r"strength\s*(\d+)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _parse_capacity(text: str) -> int:
    if "+" in text:
        parts = text.split("+", 1)
        try:
            return int(parts[0]) + int(parts[1])
        except ValueError:
            return 0
    try:
        return int(text)
    except ValueError:
        return 0


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default=DEFAULT_INPUT_DIR)
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--pdf", action="append", help="Only parse specific PDF filename(s)")
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    input_dir = Path(args.input_dir)
    out_dir = Path(args.out_dir)

    if not input_dir.exists():
        print(f"Input dir not found: {input_dir}", file=sys.stderr)
        return 2

    pdfs = sorted(input_dir.glob("*.pdf"))
    if args.pdf:
        allowed = set(args.pdf)
        pdfs = [p for p in pdfs if p.name in allowed]
    else:
        pdfs = [p for p in pdfs if p.name == DEFAULT_CORE_PDF]

    if not pdfs:
        print("No PDFs found to parse.", file=sys.stderr)
        return 2

    cache = PdfTextCache(out_dir)

    all_items: List[Dict] = []
    all_macros: List[Dict] = []
    all_armor: List[Dict] = []
    all_melee: List[Dict] = []
    all_melee_macros: List[Dict] = []
    all_ranged: List[Dict] = []
    all_ranged_macros: List[Dict] = []
    all_features: List[Dict] = []
    all_backgrounds: List[Dict] = []
    all_bloodlines: List[Dict] = []
    all_rituals: List[Dict] = []
    all_ritual_macros: List[Dict] = []
    all_secondary: List[Dict] = []

    for pdf in pdfs:
        text_path = cache.ensure_text(pdf)
        text = text_path.read_text(encoding="utf-8", errors="ignore")
        lines = normalize_lines(text)

        pipeline = ExtractorPipeline(pdf.stem)
        results = pipeline.run(lines)

        all_items.extend(results.get("powers", []))
        all_macros.extend(results.get("macros", []))
        all_armor.extend(results.get("armor", []))
        all_melee.extend(results.get("melee", []))
        all_melee_macros.extend(results.get("melee_macros", []))
        all_ranged.extend(results.get("ranged", []))
        all_ranged_macros.extend(results.get("ranged_macros", []))
        all_features.extend(results.get("features", []))
        all_backgrounds.extend(results.get("backgrounds", []))
        all_bloodlines.extend(results.get("bloodlines", []))
        all_rituals.extend(results.get("rituals", []))
        all_ritual_macros.extend(results.get("ritual_macros", []))
        all_secondary.extend(results.get("secondary_abilities", []))

    # Output compendium packs (NDJSON)
    packs_dir = out_dir / "packs"
    write_ndjson(packs_dir / "v20a-powers.db", all_items)
    write_ndjson(packs_dir / "v20a-macros.db", all_macros)
    write_ndjson(packs_dir / "v20a-armor.db", all_armor)
    write_ndjson(packs_dir / "v20a-melee.db", all_melee)
    write_ndjson(packs_dir / "v20a-melee-macros.db", all_melee_macros)
    write_ndjson(packs_dir / "v20a-ranged.db", all_ranged)
    write_ndjson(packs_dir / "v20a-ranged-macros.db", all_ranged_macros)
    write_ndjson(packs_dir / "v20a-features.db", all_features)
    write_ndjson(packs_dir / "v20a-backgrounds.db", all_backgrounds)
    write_ndjson(packs_dir / "v20a-bloodlines.db", all_bloodlines)
    write_ndjson(packs_dir / "v20a-rituals.db", all_rituals)
    write_ndjson(packs_dir / "v20a-rituals-macros.db", all_ritual_macros)
    write_ndjson(packs_dir / "v20a-secondary-abilities.db", all_secondary)

    # Summary for quick inspection
    summary = {
        "powers": len(all_items),
        "macros": len(all_macros),
        "armor": len(all_armor),
        "melee": len(all_melee),
        "melee_macros": len(all_melee_macros),
        "ranged": len(all_ranged),
        "ranged_macros": len(all_ranged_macros),
        "features": len(all_features),
        "backgrounds": len(all_backgrounds),
        "bloodlines": len(all_bloodlines),
        "rituals": len(all_rituals),
        "ritual_macros": len(all_ritual_macros),
        "secondary_abilities": len(all_secondary),
        "source_pdfs": [p.name for p in pdfs],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
