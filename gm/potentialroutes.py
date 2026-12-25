#!/usr/bin/env python3
"""Validated native operator-potential upgrade route.

The game request contains ``charInstId``, ``itemId`` and ``targetRank``; there
is no request ``count`` field. The server derives the item cost from the item
table: one operator token, one activity-specific token, or four class/rarity
tokens. Full-potential vouchers are handled by a separate native request and
are intentionally not accepted here.
"""
from __future__ import annotations

from copy import deepcopy

from . import mailcore as mc

PATHS = {"/charBuild/boostPotential"}


def _index(value, label: str) -> int:
    if type(value) is int:
        result = value
    elif isinstance(value, str) and value.isdigit():
        result = int(value)
    else:
        raise ValueError(f"{label}格式无效")
    if result < 0:
        raise ValueError(f"{label}无效")
    return result


def _tables(tables: dict) -> tuple[dict, dict, dict, dict]:
    if not isinstance(tables, dict):
        raise ValueError("干员或潜能道具配置不可用")
    characters = tables.get("characters") or tables.get("character_table")
    if isinstance(characters, dict) and "characters" in characters:
        characters = characters["characters"]

    config = tables.get("item_table") or tables.get("itemTable")
    items = tables.get("items")
    if isinstance(config, dict):
        items = config.get("items")
        potential_items = config.get("potentialItems")
        activity_characters = config.get("activityPotentialCharacters")
    else:
        if isinstance(items, dict) and isinstance(items.get("items"), dict):
            config = items
            items = config.get("items")
            potential_items = config.get("potentialItems")
            activity_characters = config.get("activityPotentialCharacters")
        else:
            potential_items = tables.get("potentialItems")
            activity_characters = tables.get("activityPotentialCharacters")
    if not all(isinstance(value, dict) for value in
               (characters, items, potential_items, activity_characters)):
        raise ValueError("干员或潜能道具配置不可用")
    return characters, items, potential_items, activity_characters


def _item_type(item: dict) -> str | None:
    if not isinstance(item, dict):
        return None
    value = item.get("type") or item.get("itemType")
    return value if isinstance(value, str) else None


def _rarity_rank(value) -> int | None:
    if type(value) is int and 0 <= value <= 5:
        return value
    if isinstance(value, str) and value.startswith("TIER_") and value[5:].isdigit():
        rarity = int(value[5:])
        if 1 <= rarity <= 6:
            return rarity - 1
    return None


def _max_rank(definition: dict) -> int:
    ranks = definition.get("potentialRanks")
    configured = definition.get("maxPotentialLevel")
    if not isinstance(ranks, list) or type(configured) is not int or configured < 0:
        raise ValueError("干员潜能配置异常")
    # potentialRanks contains one entry for each upgrade rank (rank 1..N),
    # while a newly recruited operator starts at potentialRank=0.
    return min(configured, len(ranks))


def _allowed_items(char_id: str, definition: dict, items: dict,
                   potential_items: dict, activity_characters: dict) -> dict[str, tuple[int, str]]:
    """Return ``itemId -> (cost, source)`` for this operator, per V078 tables."""
    allowed: dict[str, tuple[int, str]] = {}

    # Current and classic operator-specific tokens are both valid even when
    # class-wide potential items are disallowed for this operator.
    for specific_id in (definition.get("potentialItemId"),
                        definition.get("classicPotentialItemId")):
        if (isinstance(specific_id, str)
                and _item_type(items.get(specific_id, {})) == "MATERIAL"):
            allowed[specific_id] = (1, "character")

    # Universal tokens are indexed by rarity rank and profession, and cost 4.
    if definition.get("canUseGeneralPotentialItem") is True:
        rarity_rank = _rarity_rank(definition.get("rarity"))
        profession = definition.get("profession")
        tier = potential_items.get(str(rarity_rank), {}) if rarity_rank is not None else {}
        general_id = tier.get(profession) if isinstance(tier, dict) and isinstance(profession, str) else None
        if isinstance(general_id, str) and _item_type(items.get(general_id, {})) == "MATERIAL":
            allowed[general_id] = (4, "general")

    # Activity-specific potential items are exact one-character mappings and
    # cost one per rank. Reject a dangling/mismatched character-table reference.
    if definition.get("canUseActivityPotentialItem") is True:
        activity_id = definition.get("activityPotentialItemId")
        mapped = activity_characters.get(activity_id) if isinstance(activity_id, str) else None
        mapped_char = mapped.get("charId") if isinstance(mapped, dict) else None
        if (mapped_char == char_id and isinstance(activity_id, str)
                and _item_type(items.get(activity_id, {})) == "ACTIVITY_POTENTIAL"):
            allowed[activity_id] = (1, "activity")
    return allowed


def apply(user: dict, body: dict, tables: dict) -> tuple[dict, dict]:
    """Calculate one legal, consecutive potential upgrade without mutating input."""
    if not isinstance(user, dict) or not isinstance(body, dict):
        raise ValueError("请求或账号数据格式无效")
    char_inst_id = _index(body.get("charInstId"), "charInstId")
    if char_inst_id <= 0:
        raise ValueError("charInstId无效")
    item_id = body.get("itemId")
    if not isinstance(item_id, str) or not item_id:
        raise ValueError("缺少潜能道具编号")
    target_rank = body.get("targetRank")
    if type(target_rank) is not int:
        raise ValueError("targetRank必须是整数")

    characters, items, potential_items, activity_characters = _tables(tables)
    troop = user.get("troop")
    chars = troop.get("chars") if isinstance(troop, dict) else None
    if not isinstance(chars, dict):
        raise ValueError("账号干员数据不可用")
    char_key = str(char_inst_id)
    operator = chars.get(char_key)
    if not isinstance(operator, dict):
        raise ValueError("找不到该干员实例")
    char_id = operator.get("charId")
    if not isinstance(char_id, str) or not char_id.startswith("char_"):
        raise ValueError("目标不是可提升潜能的干员")
    definition = characters.get(char_id)
    if not isinstance(definition, dict) or definition.get("isNotObtainable"):
        raise ValueError("干员配置不存在或不可获得")

    max_rank = _max_rank(definition)
    current_rank = operator.get("potentialRank")
    if type(current_rank) is not int or current_rank < 0 or current_rank > max_rank:
        raise ValueError("账号干员潜能等级异常")
    if current_rank >= max_rank:
        raise ValueError("该干员潜能已满")
    if target_rank != current_rank + 1 or target_rank > max_rank:
        raise ValueError("潜能只能逐级提升至干员合法上限")

    allowed = _allowed_items(char_id, definition, items, potential_items, activity_characters)
    if item_id not in allowed:
        raise ValueError("该道具不能用于此干员的潜能提升")
    cost, _source = allowed[item_id]
    inventory = user.get("inventory")
    if not isinstance(inventory, dict):
        raise ValueError("账号库存数据不可用")
    count = inventory.get(item_id, 0)
    if type(count) is not int or count < 0:
        raise ValueError("潜能道具库存异常")
    if count < cost:
        raise ValueError(f"潜能道具不足：需要 {cost}，当前 {count}")

    updated = deepcopy(user)
    updated["inventory"][item_id] = count - cost
    updated["troop"]["chars"][char_key]["potentialRank"] = target_rank
    response = {
        "result": 1,
        "playerDataDelta": {
            "deleted": {},
            "modified": {
                "inventory": {item_id: count - cost},
                "troop": {"chars": {char_key: {"potentialRank": target_rank}}},
            },
        },
    }
    return updated, response


def handle(uid: int, body: dict) -> tuple[int, dict]:
    """Persist one upgrade with the existing locked, backup-before-write path."""
    before = mc.get_user_json(uid)
    after, response = apply(before, body, {
        "characters": mc.load_characters(),
        "item_table": mc._load_json("item_table.json"),
    })
    # coupon_use is the existing transaction/backup reason for an item use;
    # mailcore intentionally remains untouched in this isolated route change.
    response["backup"] = mc._save_module_change(uid, before, after, "coupon_use")
    return 200, response


def supplement_activity_materials(uid: int) -> dict:
    """Supply only missing, explicitly mapped welfare tokens; never upgrade ranks."""
    before = mc.get_user_json(uid)
    after = deepcopy(before)
    characters = mc.load_characters()
    config = mc._load_json('item_table.json')
    supplied = {}
    for operator in after.get('troop', {}).get('chars', {}).values():
        cid = operator.get('charId')
        definition = characters.get(cid, {})
        activity_id = definition.get('activityPotentialItemId')
        if not activity_id:
            continue
        allowed = _allowed_items(cid, definition, config['items'],
                                 config['potentialItems'], config['activityPotentialCharacters'])
        if activity_id not in allowed:
            continue
        rank = operator.get('potentialRank')
        if type(rank) is not int or not 0 <= rank <= _max_rank(definition):
            continue
        inventory = after.setdefault('inventory', {})
        remaining = _max_rank(definition) - rank
        available = sum(max(0, inventory.get(item_id, 0)) // cost
                        for item_id, (cost, _) in allowed.items())
        missing = max(0, remaining - available)
        if missing:
            inventory[activity_id] = inventory.get(activity_id, 0) + missing
            supplied[activity_id] = missing
    backup = mc._save_module_change(uid, before, after, 'potential_materials')
    return {'uid': uid, 'supplied': supplied, 'backup': backup}
