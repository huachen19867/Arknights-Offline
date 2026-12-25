"""Phantom's castle nodes and ending prerequisites, using the V080 scene IDs."""

import json
from functools import lru_cache
from pathlib import Path

PREFIX = "rogue_1_relic_"
REPEATABLE = {
    "scene_hp_enter",
    "scene_gold_enter",
    "scene_population_enter",
    "scene_trade1_enter",
}


REQUIRED = {
    "choice_blood2_1": ("m07",),
    "choice_bottle3_1": ("m13",),
    "choice_bottle4_1": ("m13", "m14"),
    "choice_bottle4_2": ("m13",),
    "choice_bottle4_3": ("m14",),
}


def held(current):
    return {
        r["id"] for r in current["inventory"]["relic"].values() if not r.get("used")
    }


@lru_cache(maxsize=1)
def floors():
    return json.loads(
        Path(__file__)
        .with_name("rlv2")
        .joinpath("data/phantom_event_floors.json")
        .read_bytes()
    )


def eligible_incidents(current, private, entries, user):
    zone = current["player"]["cursor"]["zone"]
    owned = held(current)
    record = (
        (user or {})
        .get("rlv2", {})
        .get("outer", {})
        .get("rogue_1", {})
        .get("record", {})
        .get("endingCnt", {})
    )
    cleared = {
        key
        for mode in ("NORMAL", "HARD")
        for key, count in record.get(mode, {}).items()
        if count
    }
    seen = private.setdefault("phantomSeen", [])
    prerequisites = {
        "scene_side2_enter": "m16",
        "scene_side3_enter": "m17",
        "scene_hidden2_enter": "m20",
        "scene_writer2_enter": "n01",
    }
    pool = [
        key
        for key in entries
        if zone in floors().get(key, ())
        and (key not in seen or key in REPEATABLE)
        and (key not in prerequisites or PREFIX + prerequisites[key] in owned)
    ]
    unlock = {
        "scene_side1_enter": "ro_ending_1" in cleared,
        "scene_hidden1_enter": "ro_ending_2" in cleared,
        "scene_writer1_enter": bool(cleared),
    }
    pool = [s for s in pool if unlock.get(s, True)]
    weighted = sorted(pool)
    game = current["game"]
    if game.get("mode") == "NORMAL" and game.get("modeGrade", 0) >= 10:
        for sid in sorted(pool):
            if sid.startswith("scene_side"):
                weighted.append(sid)
            elif sid.startswith(("scene_hidden", "scene_writer")):
                weighted.extend((sid, sid))
    return weighted


def incident(current, private, entries, rng, user):
    weighted = eligible_incidents(current, private, entries, user)
    if not weighted:
        raise ValueError('本层没有可用的傀影事件')
    key = rng.choice(weighted)
    seen = private.setdefault('phantomSeen', [])
    if key not in seen:
        seen.append(key)
    return key


@lru_cache(maxsize=1)
def shop_prices():
    path = Path(__file__).with_name("rlv2") / "data" / "phantom_shop_prices.json"
    return json.loads(path.read_bytes())


def upgrade_reward_item(current, detail, item_id, mask):
    """Apply active change_reward relics (e.g. class protocol upgrades)."""
    if (current.get("game") or {}).get("theme") != "rogue_1":
        return item_id
    from .rogueimmediate import board

    result = item_id
    for item in (current.get("inventory", {}).get("relic") or {}).values():
        if not isinstance(item, dict) or item.get("used"):
            continue
        for buff in (detail.get("relics", {}).get(item.get("id")) or {}).get("buffs") or []:
            if buff.get("key") != "change_reward":
                continue
            fields = board(buff)
            masks = str(fields.get("mask") or "").split(",")
            target = fields.get("to")
            if (
                mask in masks
                and fields.get("from") == result
                and target
                and target in (detail.get("items") or {})
            ):
                result = target
    return result


def on_zone_enter(current, detail):
    """Increment layer_zone_in_up_elite_down relics when entering a new floor."""
    from .rogueimmediate import board

    for item in (current.get("inventory", {}).get("relic") or {}).values():
        if not isinstance(item, dict) or item.get("used"):
            continue
        for buff in (detail.get("relics", {}).get(item.get("id")) or {}).get("buffs") or []:
            if buff.get("key") != "layer_zone_in_up_elite_down":
                continue
            fields = board(buff)
            maximum = int(fields.get("max", 99))
            step = int(fields.get("up_layer", 0))
            if step > 0:
                item["layer"] = min(maximum, max(0, int(item.get("layer", 0))) + step)


def on_elite_victory(current, detail):
    """Decrement layer_zone_in_up_elite_down relics on emergency battle victory."""
    from .rogueimmediate import board

    for item in (current.get("inventory", {}).get("relic") or {}).values():
        if not isinstance(item, dict) or item.get("used"):
            continue
        for buff in (detail.get("relics", {}).get(item.get("id")) or {}).get("buffs") or []:
            if buff.get("key") != "layer_zone_in_up_elite_down":
                continue
            fields = board(buff)
            step = int(fields.get("down_layer", 0))
            if step > 0:
                item["layer"] = max(0, int(item.get("layer", 0)) - step)


def enter_node(current, detail, private, key, *, combat, node_type=0):
    """Apply the active relics once, before the node's scene or battle opens."""
    from .rogueimmediate import board, reward_count

    entry = [current["player"]["cursor"]["zone"], key]
    if private.get("phantomLastEntry") == entry:
        return
    private["phantomLastEntry"] = entry
    node_kind = "BAT" if combat else "NOBAT"
    hp_cost = gold_cost = gold_gain = hope_gain = 0
    for item in current["inventory"]["relic"].values():
        if item.get("used"):
            continue
        for buff in detail["relics"].get(item["id"], {}).get("buffs") or []:
            effect = buff.get("key")
            if effect == "layer_node_in":
                fields = board(buff)
                if node_type == 128 and "ENTERTAINMENT" in str(fields.get("node") or "").split(","):
                    maximum = int(fields.get("max", 99))
                    item["layer"] = min(maximum, max(0, int(item.get("layer", 0))) + 1)
                continue
            if effect not in ("node_into_cost", "node_into_reward"):
                continue
            fields = board(buff)
            if node_kind not in fields["node"].split(","):
                continue
            count = reward_count(fields, cost=True)
            resource = fields["id"]
            if effect == "node_into_cost" and resource == "rogue_1_hp":
                hp_cost += count
            elif effect == "node_into_cost" and resource == "rogue_1_gold":
                gold_cost += count
            elif effect == "node_into_reward" and resource == "rogue_1_gold":
                gold_gain += count
            elif effect == "node_into_reward" and resource == "rogue_1_population":
                hope_gain += count
    prop = current["player"]["property"]
    if hp_cost and prop["hp"]["current"] > 1:
        prop["hp"]["current"] = max(1, prop["hp"]["current"] - hp_cost)
    prop["gold"] = max(0, prop["gold"] - gold_cost) + gold_gain
    prop["population"]["max"] += hope_gain


def grade_grants(current, detail, private, zone, now, rng):
    """Grant difficulty items at creation (zone 0) or the first qualifying entry."""
    from .rogueengine import add_relic
    from .roguerewards import relic_pool, unlocked_relic_ids

    grade = current["game"]["modeGrade"]
    if current["game"]["mode"] != "NORMAL":
        return
    if zone == 0 and grade >= 3:
        numbers = range(7, 13) if grade >= 13 else range(1, 7) if grade >= 4 else range(13, 17)
    elif zone == 3 and grade >= 7:
        numbers = range(13, 17)
    elif zone == 5 and grade >= 15:
        numbers = range(1, 7)
    else:
        return
    claimed = private.setdefault("phantomGradeGrants", [])
    if zone in claimed:
        return
    owned = held(current)
    choices = [PREFIX + f"c{n:02}" for n in numbers]
    items = [rng.choice([key for key in choices if key not in owned] or choices)]
    unlocked = unlocked_relic_ids(private)
    if zone != 3:
        candidates = [key for key in relic_pool(current, detail, unlocked_ids=unlocked)
                      if key in shop_prices()]
        if zone == 5:
            for price in (16, 12, 8):
                tier = [key for key in candidates if shop_prices()[key] == price]
                if tier:
                    candidates = tier
                    break
        if candidates:
            items.append(rng.choice(candidates))
        else:
            items.append(PREFIX + "r01")
    for key in items:
        add_relic(current, detail, key, now, rng=rng, unlocked_ids=unlocked, reserved_indices=("r_0",))
    claimed.append(zone)


def menu(scene, rng):
    if scene == "rest":
        numbers = [1] + sorted(rng.sample([2, 3, 4], 2))
    else:
        numbers = {
            "ent1": [1, 8],
            "ent2": [1, 4],
            "ent3": [1, 2, 3, 5],
            "ent4": [1, 2, 9],
            "treasure1": [1],
            "treasure2": [1, 2],
        }[scene]
    return [f"choice_{scene}_{i}" for i in numbers]


COSTS = {
    "choice_ent1_1": ("gold", 2),
    "choice_ent2_1": ("gold", 5),
    "choice_ent3_1": ("hp", 2),
    "choice_ent3_2": ("hp", 3),
    "choice_ent3_3": ("hp", 6),
    "choice_ent4_1": ("hope", 2),
    "choice_ent4_2": ("hope", 1),
}


def available(prop, kind):
    if kind == "hp":
        return prop["hp"]["current"] - 1
    if kind == "hope":
        return prop["population"]["max"] - prop["population"]["cost"]
    return prop["gold"]


def scene_content(current, detail, scene_id, choices):
    from .roguebattle import _scene_content

    content = _scene_content(scene_id, choices, detail)
    free_ent = (
        active_capsule_id(current) == "rogue_1_capsule_13"
        and scene_id.startswith(("scene_ent1_", "scene_ent2_", "scene_ent3_", "scene_ent4_"))
    )
    for cid in choices:
        if cid in COSTS:
            kind, price = COSTS[cid]
            content["scene"]["choices"][cid] = (
                True if free_ent else available(current["player"]["property"], kind) >= price
            )
    return content


def open_scene(current, detail, node_type, rng, *, private=None, now=0):
    if node_type == 16:
        scene = "rest"
        cid = active_capsule_id(current)
        if cid == "rogue_1_capsule_12" and isinstance(private, dict):
            private["phantomRestMult"] = 2
        elif cid == "rogue_1_capsule_25" and isinstance(private, dict):
            prop = current["player"]["property"]
            hp_cur = int(prop["hp"].get("current") or 1)
            prop["hp"]["current"] = max(1, hp_cur - hp_cur // 2)
            gold_cur = int(prop.get("gold") or 0)
            prop["gold"] = max(0, gold_cur - gold_cur // 2)
            private["phantomRestMult"] = 3
        elif cid == "rogue_1_capsule_18":
            prop = current["player"]["property"]
            prop["hp"]["current"] = max(1, int(prop["hp"].get("current") or 1) - 2)
            from .rogueengine import add_ticket
            pool = sorted(
                t for t, dfn in (detail.get("recruitTickets") or {}).items()
                if t.startswith("rogue_1_recruit_ticket_")
                and len(dfn.get("professionList") or []) == 1
            )
            if pool:
                tkey = add_ticket(current, rng.choice(pool), now, source="event")
                if isinstance(private, dict):
                    private.setdefault("phantomGuaranteeTemp6", []).append(tkey)
            clear_capsule(current)
    elif node_type == 64:
        scene = rng.choice(("treasure1", "treasure2"))
    else:
        scene = rng.choice(("ent1", "ent2", "ent3", "ent4"))
        if active_capsule_id(current) == "rogue_1_capsule_26":
            prop = current["player"]["property"]
            hp = prop["hp"]
            hp["current"] = int(hp.get("current") or 0) + 3
            if hp.get("max", 0) > 0:
                hp["current"] = min(hp["current"], hp["max"])
            prop["population"]["max"] = int(prop["population"].get("max") or 0) + 3
            prop["gold"] = int(prop.get("gold") or 0) + 3
            if isinstance(private, dict):
                private["phantomEnt26Spent"] = {"gold": 0, "hope": 0, "hp": 0}
    choices = menu(scene, rng)
    current["player"]["pending"].insert(
        0,
        {
            "type": "SCENE",
            "content": scene_content(current, detail, f"scene_{scene}_enter", choices),
        },
    )
    current["player"]["state"] = "PENDING"


def select(current, detail, private, choice, now, rng, extra):
    from . import roguebattle as battle
    from .rogueengine import add_relic
    from .roguerewards import relic_pool, unlocked_relic_ids

    row = current["player"]["pending"][0]
    scene = row["content"]["scene"]
    family = scene["id"].split("_")[1]
    if family == "3" and choice in {f"choice_3_{n}" for n in range(1, 6)}:
        attempt = int(choice[-1])
        prop = current["player"]["property"]
        if prop["gold"] < 3:
            raise ValueError("本次音乐挑战需要3源石锭")
        prop["gold"] -= 3
        success = rng.randrange(5) < attempt
        follow = (
            ["choice_3_6"] if success else [f"choice_3_{attempt + 1}", "choice_3_8"]
        )
        row["content"] = battle._scene_content(
            f"scene_3_{5 if success else attempt}", follow, detail, current=current
        )
        return True
    if (
        family not in ("rest", "treasure1", "treasure2", "ent1", "ent2", "ent3", "ent4")
        or choice == "choice_leave"
    ):
        return False
    if not scene["choices"].get(choice) or not choice.startswith(
        "choice_" + family + "_"
    ):
        raise ValueError("当前节点没有该选项")
    i = int(choice.rsplit("_", 1)[1])
    prop = current["player"]["property"]
    cost = COSTS.get(choice)
    if cost:
        kind, value = cost
        if family.startswith("ent") and active_capsule_id(current) == "rogue_1_capsule_13":
            clear_capsule(current)
        else:
            if available(prop, kind) < value:
                raise ValueError("资源不足，无法选择该选项")
            if kind == "gold":
                prop["gold"] -= value
            elif kind == "hope":
                prop["population"]["max"] -= value
            else:
                prop["hp"]["current"] -= value
            if family.startswith("ent") and active_capsule_id(current) == "rogue_1_capsule_26":
                spent = private.setdefault("phantomEnt26Spent", {"gold": 0, "hope": 0, "hp": 0})
                spent[kind] = int(spent.get(kind) or 0) + value
    rest_mult = 1
    if family == "rest":
        rest_mult = int(private.pop("phantomRestMult", 1) or 1)
        if active_capsule_id(current) in ("rogue_1_capsule_12", "rogue_1_capsule_25"):
            clear_capsule(current)
    next_scene = detail["choices"][choice]["nextSceneId"]
    follow = ["choice_leave"]
    if next_scene is None:
        results = {
            ("ent1", 1): range(2, 8),
            ("ent2", 1): (2, 3),
            ("ent4", 1): (3, 4, 5),
            ("ent4", 2): (3, 4, 5, 6, 7, 8),
        }
        result = rng.choice(results[family, i])
        next_scene = f"scene_{family}_{result - 1 if family == 'ent4' else result}"
        follow = [f"choice_{family}_{result}"]
    elif (
        family in ("ent1", "ent2", "ent4") and next_scene == f"scene_{family}_1"
    ) or next_scene.endswith("_enter"):
        follow = menu(family, rng)
    elif family == "ent4" and i == 8:
        next_scene = "scene_ent4_1"
        follow = menu(family, rng)
    key = (family, i)
    heal = {("rest", 1): 5 * rest_mult, ("ent1", 4): 1, ("ent4", 4): 4, ("ent4", 6): 2}.get(key, 0)
    if heal:
        hp = prop["hp"]
        hp["current"] += heal
        if hp["max"] > 0:
            hp["current"] = min(hp["current"], hp["max"])
    prop["gold"] += {
        ("ent1", 2): 1,
        ("ent1", 3): 3,
        ("ent1", 7): 5,
        ("ent3", 1): 6,
        ("ent4", 5): 7,
        ("ent4", 7): 2,
    }.get(key, 0)
    if key == ("rest", 3):
        prop["population"]["max"] += 3 * rest_mult
    if key == ("rest", 4):
        prop["capacity"] += 1 * rest_mult
    if key in (("rest", 2), ("ent3", 2)):
        item = (
            "rogue_1_upgrade_ticket_all"
            if family == "rest"
            else "rogue_1_recruit_ticket_"
        )
        battle._grant_event_item(current, detail, "rogue_1", item, now, extra, rng)
        if key == ("rest", 2) and rest_mult > 1:
            from .roguetickets import grant_ticket
            for _ in range(rest_mult - 1):
                grant_ticket(current, detail, "rogue_1_upgrade_ticket_all", now, source="event")
    if family == "rest" and active_capsule_id(current) == "rogue_1_capsule_5":
        battle._grant_event_item(current, detail, "rogue_1", "rogue_1_recruit_ticket_", now, extra, rng)
        clear_capsule(current)
    if family.startswith("treasure") or key in (
        ("ent1", 5),
        ("ent2", 2),
        ("ent3", 3),
        ("ent4", 3),
    ):
        unlocked = unlocked_relic_ids(private)
        pool = relic_pool(current, detail, unlocked_ids=unlocked)
        if key == ("treasure2", 1):
            for rarity in ("SUPER_RARE", "RARE", "NORMAL"):
                tier = [r for r in pool if detail["items"][r]["rarity"] == rarity]
                if tier:
                    pool = tier
                    break
        if not pool:
            pool = [
                k
                for k, v in detail["items"].items()
                if v.get("name") == "热水壶" and k in detail["relics"]
            ]
        if not pool:
            raise ValueError("该收藏品奖励没有有效候选")
        add_relic(
            current, detail, rng.choice(pool), now, unlocked_ids=unlocked, rng=rng
        )
    row["content"] = scene_content(current, detail, next_scene, follow)
    return True


def final_boss(current):
    owned = held(current)
    if PREFIX + "n02" in owned:
        return "ro1_b_9"
    if PREFIX + "m21" in owned:
        return "ro1_b_8"
    return None


def battle_reward(current, active, rewards):
    from .roguerewards import next_reward_index

    stage = active["stageId"]
    owned = held(current)
    item = None
    if stage == "ro1_ev_4":
        item = "n01"
    elif stage == "ro1_ev_5" and PREFIX + "n01" in owned:
        item = "n02"
    elif (
        current["player"]["cursor"]["zone"] == 3
        and active["nodeType"] == 4
        and PREFIX + "m19" in owned
    ):
        item = "m20"
    if item and PREFIX + item not in owned:
        rewards.append(
            {
                "index": next_reward_index(rewards),
                "done": False,
                "exDrop": False,
                "exDropSrc": "",
                "items": [{"sub": 0, "id": PREFIX + item, "count": 1}],
            }
        )


CAPSULE_NORMAL = (
    "rogue_1_capsule_1",
    "rogue_1_capsule_2",
    "rogue_1_capsule_3",
    "rogue_1_capsule_4",
    "rogue_1_capsule_5",
    "rogue_1_capsule_6",
    "rogue_1_capsule_7",
    "rogue_1_capsule_8",
    "rogue_1_capsule_9",
    "rogue_1_capsule_10",
    "rogue_1_capsule_11",
    "rogue_1_capsule_12",
    "rogue_1_capsule_13",
)
CAPSULE_CRIMSON = (
    "rogue_1_capsule_14",
    "rogue_1_capsule_16",
    "rogue_1_capsule_17",
    "rogue_1_capsule_18",
    "rogue_1_capsule_19",
    "rogue_1_capsule_21",
    "rogue_1_capsule_22",
    "rogue_1_capsule_23",
    "rogue_1_capsule_24",
    "rogue_1_capsule_25",
    "rogue_1_capsule_26",
)
_BATTLE_CAPSULES = frozenset((
    "rogue_1_capsule_1",
    "rogue_1_capsule_2",
    "rogue_1_capsule_3",
    "rogue_1_capsule_6",
    "rogue_1_capsule_14",
    "rogue_1_capsule_16",
    "rogue_1_capsule_19",
))
_ELITE_CAPSULES = frozenset(("rogue_1_capsule_7", "rogue_1_capsule_8", "rogue_1_capsule_21"))


def active_capsule_id(current):
    if (current.get("game") or {}).get("theme") != "rogue_1":
        return None
    cap = (current.get("buff") or {}).get("capsule")
    if isinstance(cap, dict) and cap.get("active") and isinstance(cap.get("id"), str):
        return cap["id"]
    return None


def clear_capsule(current):
    if isinstance(current.get("buff"), dict):
        current["buff"]["capsule"] = None


def roll_capsule(current, detail, user, stage_id, *, now, rng):
    """Roll a Phantom troupe play / crimson illusion (capsule) after battle."""
    if (current.get("game") or {}).get("theme") != "rogue_1":
        return None
    if active_capsule_id(current) is not None:
        return None
    prob = float((detail.get("stages", {}).get(stage_id) or {}).get("capsuleProb") or 0)
    if prob <= 0 or rng.random() >= prob:
        return None
    grade = int((current.get("game") or {}).get("modeGrade") or 0)
    crimson_weight = 0.65 if grade >= 10 else 0.40
    pool = [c for c in (CAPSULE_CRIMSON if rng.random() < crimson_weight else CAPSULE_NORMAL)
            if c in (detail.get("capsuleDict") or {})]
    if not pool:
        return None
    cid = rng.choice(pool)
    current.setdefault("buff", {"tmpHP": 0, "capsule": None, "squadBuff": []})["capsule"] = {
        "id": cid,
        "ts": int(now),
        "active": True,
    }
    return cid


def capsule_battle_buffs(current, *, node_type):
    cid = active_capsule_id(current)
    if cid == "rogue_1_capsule_6":
        return [{
            "key": "char_attribute_mul",
            "blackboard": [
                {"key": "atk", "value": 0.15, "valueStr": None},
                {"key": "max_hp", "value": 0.15, "valueStr": None},
            ],
        }]
    if cid == "rogue_1_capsule_19":
        return [{
            "key": "char_attribute_mul",
            "blackboard": [
                {"key": "atk", "value": 0.30, "valueStr": None},
                {"key": "max_hp", "value": -0.30, "valueStr": None},
            ],
        }]
    if node_type == 2 and cid == "rogue_1_capsule_8":
        return [{
            "key": "enemy_attribute_mul",
            "blackboard": [
                {"key": "move_speed", "value": -0.50, "valueStr": None},
                {"key": "selector.enemy_level_type", "value": 0.0, "valueStr": "NORMAL|ELITE"},
            ],
        }]
    if node_type == 2 and cid == "rogue_1_capsule_21":
        return [{
            "key": "enemy_attribute_mul",
            "blackboard": [
                {"key": "max_hp", "value": 1.0, "valueStr": None},
                {"key": "move_speed", "value": -0.75, "valueStr": None},
                {"key": "selector.enemy_level_type", "value": 0.0, "valueStr": "NORMAL|ELITE"},
            ],
        }]
    return []


def on_battle_start_capsule(current, private, *, node_type):
    cid = active_capsule_id(current)
    battle = private.get("battle")
    if not cid or not isinstance(battle, dict):
        return
    if cid == "rogue_1_capsule_1":
        buff_block = current.setdefault("buff", {"tmpHP": 0, "capsule": None, "squadBuff": []})
        buff_block["tmpHP"] = int(buff_block.get("tmpHP") or 0) + 5
        battle["capsuleTmpHp"] = 5
    elif cid == "rogue_1_capsule_14":
        hp = current["player"]["property"]["hp"]
        hp["current"] = max(1, int(hp.get("current") or 1) - 5)
        battle["capsule14"] = True


def on_battle_finish_capsule(current, detail, private, *, node_type, hp_damage, exp, gold, rewards, rng, now):
    battle = private.get("battle") if isinstance(private.get("battle"), dict) else {}
    tmp_bonus = int(battle.get("capsuleTmpHp") or 0)
    if tmp_bonus > 0 and isinstance(current.get("buff"), dict):
        current["buff"]["tmpHP"] = max(0, int(current["buff"].get("tmpHP") or 0) - tmp_bonus)
    cid = active_capsule_id(current)
    if cid == "rogue_1_capsule_2":
        gold = (gold * 3) // 2
    elif cid == "rogue_1_capsule_3":
        exp = exp * 2
    elif cid == "rogue_1_capsule_14" and battle.get("capsule14"):
        hp = current["player"]["property"]["hp"]
        hp["current"] = int(hp.get("current") or 0) + 10
        if hp.get("max", 0) > 0:
            hp["current"] = min(hp["current"], hp["max"])
    elif cid == "rogue_1_capsule_16" and hp_damage > 0:
        from .roguerewards import next_reward_index, relic_pool, unlocked_relic_ids
        pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        if pool:
            rewards.append({
                "index": next_reward_index(rewards),
                "done": False,
                "exDrop": True,
                "exDropSrc": cid,
                "items": [{"sub": 0, "id": rng.choice(pool), "count": 1}],
            })
    if cid in _BATTLE_CAPSULES or (node_type == 2 and cid in _ELITE_CAPSULES):
        clear_capsule(current)
    return exp, gold


def on_incident_enter_capsule(current, detail, private, *, rng, now):
    cid = active_capsule_id(current)
    if cid not in ("rogue_1_capsule_9", "rogue_1_capsule_10", "rogue_1_capsule_22", "rogue_1_capsule_23"):
        return
    prop = current["player"]["property"]
    hp = prop["hp"]
    if cid == "rogue_1_capsule_9":
        hp["current"] = int(hp.get("current") or 0) + 1
        if hp.get("max", 0) > 0:
            hp["current"] = min(hp["current"], hp["max"])
        clear_capsule(current)
    elif cid == "rogue_1_capsule_10":
        prop["gold"] = int(prop.get("gold") or 0) + 3
        clear_capsule(current)
    elif cid == "rogue_1_capsule_22":
        if rng.random() < 0.5:
            from .rogueengine import add_relic
            from .roguerewards import relic_pool, unlocked_relic_ids
            pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
            if pool:
                add_relic(current, detail, rng.choice(pool), now, rng=rng,
                          unlocked_ids=unlocked_relic_ids(private))
            clear_capsule(current)
        else:
            hp["current"] = max(1, int(hp.get("current") or 1) - 1)
    elif cid == "rogue_1_capsule_23":
        if rng.random() < 0.5:
            prop["gold"] = int(prop.get("gold") or 0) + 10
            clear_capsule(current)
        else:
            hp["current"] = max(1, int(hp.get("current") or 1) - 1)


def capsule_tmp_chars(current, detail, characters, *, rng):
    """Build one temporary E2 5* support operator for capsule_7 on emergency stages."""
    if active_capsule_id(current) != "rogue_1_capsule_7" or not characters:
        return []
    existing = {c.get("charId") for c in (current.get("troop", {}).get("chars") or {}).values()}
    from .mailcore import load_roguelike_topic
    from .rogueengine import _set_recruit_training, _temporary_source
    topic_table = load_roguelike_topic()
    configured = (topic_table.get("constant", {}).get("predefinedChars") or {})
    pool = sorted(
        cid for cid, row in configured.items()
        if row.get("canBeFree") and row.get("recruitType") == "FREE"
        and cid not in existing and cid in characters
        and characters[cid].get("rarity") == "TIER_5"
        and characters[cid].get("phases")
    )
    if not pool:
        return []
    cid = rng.choice(pool)
    source = _temporary_source(cid, characters, topic_table)
    char = characters[cid]
    candidate = dict(source)
    _set_recruit_training(candidate, source, char, characters,
                          detail["detailConst"]["charUpgradeTable"]["1"])
    candidate.update(instId=999, type="FREE", upgradePhase=1, charBuff=[])
    return [candidate]


def on_entertainment_leave_capsule(current, private, *, rng):
    if active_capsule_id(current) != "rogue_1_capsule_26":
        return
    spent = private.pop("phantomEnt26Spent", None) if isinstance(private, dict) else None
    if isinstance(spent, dict) and rng.random() < 0.5:
        prop = current["player"]["property"]
        prop["gold"] = int(prop.get("gold") or 0) + int(spent.get("gold") or 0)
        prop["population"]["max"] = int(prop["population"].get("max") or 0) + int(spent.get("hope") or 0)
        hp = prop["hp"]
        hp["current"] = int(hp.get("current") or 0) + int(spent.get("hp") or 0)
        if hp.get("max", 0) > 0:
            hp["current"] = min(hp["current"], hp["max"])
    clear_capsule(current)


def on_shop_buy_capsule(current, detail, private, *, rng, now):
    cid = active_capsule_id(current)
    if cid == "rogue_1_capsule_4":
        from .rogueengine import add_relic
        from .roguerewards import relic_pool, unlocked_relic_ids
        pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
        if pool:
            add_relic(current, detail, rng.choice(pool), now, rng=rng,
                      unlocked_ids=unlocked_relic_ids(private))
        clear_capsule(current)
    elif cid == "rogue_1_capsule_17" and isinstance(private, dict):
        count = int(private.get("capsule17ShopBuys") or 0) + 1
        private["capsule17ShopBuys"] = count
        if count >= 2:
            from .rogueengine import add_relic
            from .roguerewards import relic_pool, unlocked_relic_ids
            pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
            special = [r for r in pool if detail["items"].get(r, {}).get("rarity") in ("SUPER_RARE", "RARE")]
            chosen_pool = special or pool
            if chosen_pool:
                add_relic(current, detail, rng.choice(chosen_pool), now, rng=rng,
                          unlocked_ids=unlocked_relic_ids(private))
            private.pop("capsule17ShopBuys", None)
            clear_capsule(current)


def on_shop_leave_capsule(current, private=None):
    cid = active_capsule_id(current)
    if isinstance(private, dict):
        private.pop("capsule17ShopBuys", None)
        private.pop("capsule24Ratio", None)
    if cid in ("rogue_1_capsule_11", "rogue_1_capsule_24"):
        clear_capsule(current)


VARIATION_BASE = ("variation_3", "variation_5", "variation_7", "variation_9")
VARIATION_N8 = ("variation_10",)


def active_variations(current):
    if (current.get("game") or {}).get("theme") != "rogue_1":
        return []
    zone = str((current.get("player") or {}).get("cursor", {}).get("zone", 0))
    area = ((current.get("map") or {}).get("zones") or {}).get(zone) or {}
    raw = area.get("variation")
    return [v for v in raw if isinstance(v, str)] if isinstance(raw, list) else []


def assign_floor_variations(current, detail, private, zone, *, rng):
    """Assign N1+ Phantom floor illusions (variation) with real mechanics."""
    game = current.get("game") or {}
    if game.get("theme") != "rogue_1" or game.get("mode") != "NORMAL":
        return []
    grade = int(game.get("modeGrade") or 0)
    if grade < 1 or not (1 <= zone <= 5):
        return []
    probs = {1: 0.35, 2: 0.50, 3: 0.65, 4: 0.75, 5: 0.85}
    if rng.random() >= probs[zone]:
        return []
    defined = detail.get("variationData") or {}
    pool = [v for v in (VARIATION_BASE + (VARIATION_N8 if grade >= 8 else ())) if v in defined]
    if not pool:
        return []
    count = 1
    if grade >= 2 and len(pool) >= 2:
        double_prob = 0.45 if grade >= 8 else 0.25
        if rng.random() < double_prob:
            count = 2
    chosen = rng.sample(pool, count)
    area = current["map"]["zones"][str(zone)]
    area["variation"] = chosen
    if "variation_9" in chosen:
        current["player"]["property"]["capacity"] += 2
        private["phantomVar9Cap"] = 2
    if "variation_5" in chosen:
        private["phantomVar5Gold"] = 0
    return chosen


def leave_floor_variations(current, private):
    """Revert floor-scoped illusion adjustments when leaving a floor."""
    if not isinstance(private, dict):
        return
    cap_bonus = int(private.pop("phantomVar9Cap", 0) or 0)
    if cap_bonus > 0:
        prop = current["player"]["property"]
        prop["capacity"] = max(1, int(prop.get("capacity") or 1) - cap_bonus)
    paranoia_gold = int(private.pop("phantomVar5Gold", 0) or 0)
    if paranoia_gold > 0:
        prop = current["player"]["property"]
        prop["gold"] = max(0, int(prop.get("gold") or 0) - paranoia_gold)


def on_move_variation(current, private):
    if "variation_5" in active_variations(current) and isinstance(private, dict):
        current["player"]["property"]["gold"] += 2
        private["phantomVar5Gold"] = int(private.get("phantomVar5Gold") or 0) + 2


def variation_battle_buffs(current, detail=None):
    buffs = []
    active = active_variations(current)
    game = current.get('game') or {}
    fusion = ((detail or {}).get('fusionData') or {}).get('variation_16')
    if (game.get('mode') == 'NORMAL' and game.get('modeGrade', 0) >= 11 and fusion
            and {'variation_7', 'variation_9'}.issubset(active)):
        buffs.append({'key': 'char_attribute_mul', 'blackboard': [
            {'key': field, 'value': 1.0, 'valueStr': None}
            for field in ('respawn_time', 'max_hp', 'def')]})
    if "variation_7" in active:
        buffs.append({
            "key": "enemy_attribute_mul",
            "blackboard": [
                {"key": "atk", "value": 0.15, "valueStr": None},
                {"key": "def", "value": 0.15, "valueStr": None},
                {"key": "max_hp", "value": 0.15, "valueStr": None},
            ],
        })
    if "variation_9" in active:
        buffs.append({
            "key": "level_char_limit_add",
            "blackboard": [{"key": "value", "value": -1.0, "valueStr": None}],
        })
    if "variation_10" in active:
        buffs.append({
            "key": "enemy_attribute_mul",
            "blackboard": [{"key": "move_speed", "value": 0.30, "valueStr": None}],
        })
    return buffs


def on_battle_start_variation(current, private):
    battle = private.get("battle")
    if isinstance(battle, dict) and "variation_10" in active_variations(current):
        buff_block = current.setdefault("buff", {"tmpHP": 0, "capsule": None, "squadBuff": []})
        buff_block["tmpHP"] = int(buff_block.get("tmpHP") or 0) + 3
        battle["variationTmpHp"] = 3


def on_battle_finish_variation(current, private):
    battle = private.get("battle") if isinstance(private.get("battle"), dict) else {}
    tmp_bonus = int(battle.get("variationTmpHp") or 0)
    if tmp_bonus > 0 and isinstance(current.get("buff"), dict):
        current["buff"]["tmpHP"] = max(0, int(current["buff"].get("tmpHP") or 0) - tmp_bonus)
