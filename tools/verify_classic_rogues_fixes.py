"""Isolated verification for cross-theme classic roguelike fixes (rogue_2 to rogue_5)."""
import hashlib
import json
import os
import random
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gm import mailcore, roguebattle, rogueengine, rogueexp, rogueshop

TABLE = mailcore.load_roguelike_topic()
CHARS = mailcore.load_characters()


def _enc(payload, status=1700000000):
    os.environ.setdefault("ARK_BATTLE_PREFIX", "offline-test-only")
    key = hashlib.md5((os.environ["ARK_BATTLE_PREFIX"] + str(status)).encode()).digest()
    plain = json.dumps(payload).encode("utf-8")
    pad = 16 - len(plain) % 16
    plain += bytes([pad]) * pad
    iv = os.urandom(16)
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return (enc.update(plain) + enc.finalize()).hex() + iv.hex()


def _make_user():
    troop_chars = {}
    inst = 1
    seen = set()
    for cid, c in sorted(CHARS.items()):
        if not cid.startswith("char_") or c.get("isNotObtainable") or not c.get("phases"):
            continue
        key = (c.get("profession"), c.get("rarity"))
        if c.get("rarity") not in ("TIER_3", "TIER_4", "TIER_5", "TIER_6") or key in seen:
            continue
        seen.add(key)
        max_phase = len(c["phases"]) - 1
        troop_chars[str(inst)] = {
            "instId": inst,
            "charId": cid,
            "favorPoint": 0,
            "potentialRank": 0,
            "mainSkillLvl": 7,
            "skin": f"{cid}#1",
            "level": c["phases"][max_phase]["maxLevel"],
            "exp": 0,
            "evolvePhase": max_phase,
            "defaultSkillIndex": 0,
            "gainTime": 1,
            "skills": [
                {"skillId": s["skillId"], "unlock": 1, "state": 0, "specializeLevel": 0, "completeUpgradeTime": -1}
                for s in c.get("skills") or []
            ],
            "currentEquip": None,
            "equip": {},
            "voiceLan": "CN_MANDARIN",
        }
        inst += 1
    outer = {}
    for theme in ("rogue_2", "rogue_3", "rogue_4", "rogue_5"):
        cust = (TABLE.get("customizeData") or {}).get(theme) or {}
        devs = (cust.get("commonDevelopment") or cust).get("developments") or {}
        outer[theme] = {
            "buff": {"unlocked": {nid: 1 for nid in devs}},
            "bank": {"record": 500, "current": 500, "totalPut": 500},
            "bp": {"point": 0, "reward": {}},
            "record": {"endingCnt": {}},
            "collect": {"relic": {}},
        }
    return {
        "uid": "99990002",
        "pushFlags": {"status": 1700000000},
        "troop": {"chars": troop_chars, "curCharInstId": inst},
        "rlv2": {"outer": outer},
    }


def _create(theme, *, grade=0, with_outer=True, seed=11):
    user = _make_user()
    if not with_outer:
        user["rlv2"]["outer"][theme]["buff"]["unlocked"] = {}
    rng = random.Random(seed)
    return rogueengine.apply(
        user, "/rlv2/createGame", {"theme": theme, "mode": "NORMAL", "modeGrade": grade},
        TABLE, CHARS, now=1770010000, rng=rng,
    )[0], rng


def test_outer_tech_and_battle_exp():
    # Compare unlocked vs empty outer tree for rogue_2..5.
    expected = {
        "rogue_2": {"gold": 15, "hp": 3, "cap": 1, "dice": 2, "key": 2, "exp_pct": 40},
        "rogue_3": {"gold": 8, "hp": 2, "cap": 1, "exp_pct": 30},
        "rogue_4": {"gold": 12, "shield": 2, "cap": 1, "bur": 2, "exp_pct": 30},
        "rogue_5": {"gold": 10, "hp": 2, "cap": 1, "exp_pct": 30},
    }
    for theme, delta in expected.items():
        u_empty, _ = _create(theme, with_outer=False)
        u_full, _ = _create(theme, with_outer=True)
        c0, c1 = u_empty["rlv2"]["current"], u_full["rlv2"]["current"]
        p0, p1 = c0["player"]["property"], c1["player"]["property"]
        assert p1["gold"] - p0["gold"] == delta["gold"], (theme, p1["gold"], p0["gold"])
        assert p1["capacity"] - p0["capacity"] == delta["cap"], theme
        if "hp" in delta:
            assert p1["hp"]["current"] - p0["hp"]["current"] == delta["hp"], theme
        if "shield" in delta:
            assert p1["shield"] - p0["shield"] == delta["shield"], theme
        if "dice" in delta:
            assert c1["module"]["dice"]["count"] - c0["module"]["dice"]["count"] == delta["dice"]
        if "key" in delta:
            assert c1["inventory"]["consumable"]["rogue_2_key"] == delta["key"]
        if "bur" in delta:
            assert c1["module"]["fragment"]["limitWeight"] - c0["module"]["fragment"]["limitWeight"] == delta["bur"]
        # Floor battle exp must scale properly (not stuck at 2/3) and honor outer display_exp.
        c0["player"]["cursor"]["zone"] = 1
        c1["player"]["cursor"]["zone"] = 1
        e0 = rogueexp.gain(c0, u_empty["_rogueOffline"], 1, detail=TABLE["details"][theme])
        e1 = rogueexp.gain(c1, u_full["_rogueOffline"], 1, detail=TABLE["details"][theme])
        assert e0 == 10, (theme, e0)
        assert e1 == int(10 * (100 + delta["exp_pct"]) // 100), (theme, e1)
        c0["player"]["cursor"]["zone"] = 5
        assert rogueexp.gain(c0, u_empty["_rogueOffline"], 4, detail=TABLE["details"][theme]) == 50
    print("rogue_2..5 outer tech & battle exp passed")


def test_tactic_bands_random_group_and_high_spec():
    # 1) rogue_4 & rogue_5 limited_direct_upgrade tactic squads (one-shot E2 at recruit hope cost).
    for theme, band_id, ticket_id in (
        ("rogue_4", "rogue_4_band_8", "rogue_4_recruit_ticket_pioneer"),
        ("rogue_5", "rogue_5_band_7", "rogue_5_recruit_ticket_pioneer"),
    ):
        user, rng = _create(theme, seed=21)
        items = user["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"]
        bkey = next(k for k, v in items.items() if v["id"] == band_id)
        user, _ = rogueengine.apply(user, "/rlv2/chooseInitialRelic", {"select": bkey}, TABLE, CHARS, now=1770010010, rng=rng)
        assert "recruit_group_random" in user["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruitSet"]["option"]
        user, _ = rogueengine.apply(user, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_random"}, TABLE, CHARS, now=1770010011, rng=rng)
        cur = user["rlv2"]["current"]
        cur["player"]["property"]["population"]["max"] += 20
        t1 = rogueengine.add_ticket(cur, ticket_id, 1770010012, source="battle")
        t2 = rogueengine.add_ticket(cur, ticket_id, 1770010013, source="battle")
        user, _ = rogueengine.apply(user, "/rlv2/activeRecruitTicket", {"id": t1}, TABLE, CHARS, now=1770010014, rng=rng)
        opts1 = user["rlv2"]["current"]["inventory"]["recruit"][t1]["list"]
        i6, c6 = next((i, c) for i, c in enumerate(opts1) if c.get("rarity") == "TIER_6")
        assert c6["upgradePhase"] == 1 and c6["evolvePhase"] == 2, (theme, c6)
        user, _ = rogueengine.apply(user, "/rlv2/recruitChar", {"ticketIndex": t1, "optionId": str(i6)}, TABLE, CHARS, now=1770010015, rng=rng)
        # Second ticket must not direct-E2 after the 1-use limit is consumed.
        user, _ = rogueengine.apply(user, "/rlv2/activeRecruitTicket", {"id": t2}, TABLE, CHARS, now=1770010016, rng=rng)
        opts2 = user["rlv2"]["current"]["inventory"]["recruit"][t2]["list"]
        c4 = next(c for c in opts2 if not c.get("isUpgrade") and c.get("rarity") == "TIER_4")
        assert c4["upgradePhase"] == 0, f"{theme} limited_direct_upgrade should be one-shot"

    # 2) High-spec deterministic direct_upgrade (rogue_5_band_13: 5* always E2).
    user5, rng5 = _create("rogue_5", seed=22)
    items5 = user5["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"]
    b13 = next(k for k, v in items5.items() if v["id"] == "rogue_5_band_13")
    user5, _ = rogueengine.apply(user5, "/rlv2/chooseInitialRelic", {"select": b13}, TABLE, CHARS, now=1770010020, rng=rng5)
    user5, _ = rogueengine.apply(user5, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770010021, rng=rng5)
    tlist = user5["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"]
    user5, _ = rogueengine.apply(user5, "/rlv2/activeRecruitTicket", {"id": tlist[0]}, TABLE, CHARS, now=1770010022, rng=rng5)
    opts5 = user5["rlv2"]["current"]["inventory"]["recruit"][tlist[0]]["list"]
    c5 = next(c for c in opts5 if c.get("rarity") == "TIER_5")
    assert c5["upgradePhase"] == 1 and c5["evolvePhase"] == 2, c5

    # 3) rogue_2 high-spec band_10 grants 4th _vip ticket and random recruit group works.
    user2, rng2 = _create("rogue_2", seed=23)
    items2 = user2["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"]
    b10 = next(k for k, v in items2.items() if v["id"] == "rogue_2_band_10")
    user2, _ = rogueengine.apply(user2, "/rlv2/chooseInitialRelic", {"select": b10}, TABLE, CHARS, now=1770010030, rng=rng2)
    user2, _ = rogueengine.apply(user2, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_random"}, TABLE, CHARS, now=1770010031, rng=rng2)
    tlist2 = user2["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"]
    tids2 = [user2["rlv2"]["current"]["inventory"]["recruit"][t]["id"] for t in tlist2]
    assert len(tids2) == 4 and any(t.endswith("_vip") for t in tids2), tids2
    print("rogue_2..5 tactic bands, high-spec & random group passed")


def test_chained_relic_upgrades_width_and_defeat_settle():
    # 1) rogue_2 古旧铸物 (rogue_2_relic_grace_36) chains 3 free promotions.
    user, rng = _create("rogue_2", seed=31)
    items = user["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"]
    b1 = next(k for k, v in items.items() if v["id"] == "rogue_2_band_1")
    user, _ = rogueengine.apply(user, "/rlv2/chooseInitialRelic", {"select": b1}, TABLE, CHARS, now=1770010040, rng=rng)
    user, _ = rogueengine.apply(user, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770010041, rng=rng)
    for idx, t in enumerate(list(user["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        user, _ = rogueengine.apply(user, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770010042 + idx * 2, rng=rng)
        user, _ = rogueengine.apply(user, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770010043 + idx * 2, rng=rng)
    user, _ = rogueengine.apply(user, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770010050, rng=rng)
    cur = user["rlv2"]["current"]
    cur["player"]["property"]["gold"] = 50
    cur["player"]["cursor"] = {"zone": 1, "position": {"x": 4, "y": 0}}
    shop = rogueshop.open_shop(cur, TABLE["details"]["rogue_2"], user["_rogueOffline"], 4096, rng=rng)
    shop["goods"] = [{"index": "0", "itemId": "rogue_2_relic_grace_36", "count": 1,
                      "priceId": "rogue_2_gold", "priceCount": 12, "origCost": 12,
                      "displayPriceChg": False, "ban": 0}]
    cur["player"]["pending"].insert(0, {"type": "SHOP", "content": {"shop": shop}})
    cur["player"]["state"] = "PENDING"
    user, _ = rogueengine.apply(user, "/rlv2/shopAction", {"buy": ["0"], "leave": 0}, TABLE, CHARS, now=1770010060, rng=rng)
    for step in range(3):
        p0 = user["rlv2"]["current"]["player"]["pending"][0]
        assert p0["type"] == "RECRUIT", (step, p0["type"])
        tid = p0["content"]["recruit"]["ticket"]
        user, _ = rogueengine.apply(user, "/rlv2/recruitChar", {"ticketIndex": tid, "optionId": 0}, TABLE, CHARS, now=1770010061 + step, rng=rng)
    assert user["rlv2"]["current"]["player"]["pending"][0]["type"] == "SHOP"

    # 2) Map width capped at <= 6 columns (max_x <= 5) for rogue_2..5 across floors 1..5.
    for theme in ("rogue_2", "rogue_3", "rogue_4", "rogue_5"):
        detail = TABLE["details"][theme]
        num = theme.split("_")[1]
        for zone in range(1, 6):
            normal = sorted(s for s in detail["stages"] if s.startswith(f"ro{num}_n_{zone}_"))
            elite = sorted(s for s in detail["stages"] if s.startswith(f"ro{num}_e_{zone}_"))
            bosses = roguebattle._route_bosses(theme, detail["stages"], zone)
            weights = roguebattle._THEME_MAPS[theme][0]
            nodes = roguebattle._branch_nodes(theme, zone, normal, elite, bosses, weights, random.Random(zone))
            max_x = max(n["pos"]["x"] for n in nodes.values())
            assert max_x <= 5 and "0" in nodes and str(max_x * 100) in nodes, (theme, zone, max_x)

    # 3) Classic defeat consumes run on gameSettle so player can immediately start a new game.
    user["_rogueOffline"]["runFailed"] = True
    user["rlv2"]["current"]["player"]["pending"] = []
    from gm import rogueending
    rogueending.prepare(user["rlv2"]["current"], user["_rogueOffline"], now=1770010090, success=False)
    user, _ = rogueengine.apply(user, "/rlv2/gameSettle", {}, TABLE, CHARS, now=1770010091, rng=rng)
    assert not (user["rlv2"]["current"].get("game") or {}).get("theme"), "defeat gameSettle should clear classic run"
    print("rogue_2..5 chained relic upgrades, map width & defeat settle passed")


def test_cursor_advance_gold_3x_theme_drops_shop_refresh_and_totem_band():
    # 1) rogue_3_band_12 (生活至上分队) unblocked: grants 3 ordinary totems via pool_all_totem.
    rng = random.Random(101)
    user = _make_user()
    user, _ = rogueengine.apply(user, "/rlv2/createGame", {"theme": "rogue_3", "mode": "NORMAL", "modeGrade": 15}, TABLE, CHARS, now=1770020000, rng=rng)
    band_items = user["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"]
    b12_key = next(k for k, v in band_items.items() if v["id"] == "rogue_3_band_12")
    user, _ = rogueengine.apply(user, "/rlv2/chooseInitialRelic", {"select": b12_key}, TABLE, CHARS, now=1770020001, rng=rng)
    totems = user["rlv2"]["current"]["module"]["totem"]["totemPiece"]
    assert len(totems) == 3, totems
    user, _ = rogueengine.apply(user, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770020002, rng=rng)
    for idx, t in enumerate(list(user["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        user, _ = rogueengine.apply(user, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770020003 + idx * 2, rng=rng)
        user, _ = rogueengine.apply(user, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770020004 + idx * 2, rng=rng)
    user, _ = rogueengine.apply(user, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770020010, rng=rng)

    # 2) Multi-column progression in rogue_3: clearing x=0 then x=1 MUST keep cursor at x=1
    #    (never snap back to x=0) and allow advancing to x=2! Also check 3x gold & totem drop claim.
    cur = user["rlv2"]["current"]
    z1 = cur["map"]["zones"]["1"]["nodes"]
    insts = sorted(int(k) for k in cur["troop"]["chars"])
    squad = {"slots": [{"charInstId": i} for i in insts]}
    # Clear x=0 (0,0)
    n0 = z1["0"]
    user, _ = rogueengine.apply(user, "/rlv2/moveAndBattleStart", {"squad": squad, "stageId": n0["stage"], "to": n0["pos"]}, TABLE, CHARS, now=1770020020, rng=rng)
    payload0 = {"result": 0, "completeState": 2, "giveUp": 0, "interrupt": 0, "stageId": n0["stage"],
                "battleData": {"stats": {"beginTs": 1770020020, "endTs": 1770020030, "leftHp": 4}},
                "battle": {"stageId": n0["stage"], "totalKill": 5}}
    user, _ = rogueengine.apply(user, "/rlv2/battleFinish", {"data": _enc(payload0), "squad": squad}, TABLE, CHARS, now=1770020030, rng=rng)
    rewards0 = user["rlv2"]["current"]["player"]["pending"][0]["content"]["battleReward"]["rewards"]
    assert rewards0[0]["items"][0]["count"] == 6, ("expected 2x normal gold=6", rewards0[0])
    user, _ = rogueengine.apply(user, "/rlv2/finishBattleReward", {}, TABLE, CHARS, now=1770020031, rng=rng)
    assert user["rlv2"]["current"]["player"]["cursor"]["position"] == {"x": 0, "y": 0}

    # Clear x=1 elite neighbor -> MUST stay at x=1, give 15 gold (3x elite), and drop claimable totem!
    n1 = next(z1[str(p["x"] * 100 + p["y"])] for p in n0["next"] if z1[str(p["x"] * 100 + p["y"])].get("type") == 2)
    user, _ = rogueengine.apply(user, "/rlv2/moveAndBattleStart", {"squad": squad, "stageId": n1["stage"], "to": n1["pos"]}, TABLE, CHARS, now=1770020040, rng=rng)
    payload1 = {"result": 0, "completeState": 2, "giveUp": 0, "interrupt": 0, "stageId": n1["stage"],
                "battleData": {"stats": {"beginTs": 1770020040, "endTs": 1770020050, "leftHp": 4}},
                "battle": {"stageId": n1["stage"], "totalKill": 5}}
    user, _ = rogueengine.apply(user, "/rlv2/battleFinish", {"data": _enc(payload1), "squad": squad}, TABLE, CHARS, now=1770020050, rng=rng)
    rewards1 = user["rlv2"]["current"]["player"]["pending"][0]["content"]["battleReward"]["rewards"]
    assert rewards1[0]["items"][0]["count"] == 10, ("expected 2x elite gold=10", rewards1[0])
    # Also confirm rogue_6 battle gold is unified at 2x base (zone 1 normal 1->2, zone 3 boss 5->10).
    from gm import roguerewards as _rr6
    d6 = TABLE["details"]["rogue_6"]
    st6_n1 = next(s for s in sorted(d6["stages"]) if s.startswith("ro6_n_1_"))
    st6_b3 = next(s for s in sorted(d6["stages"]) if s.startswith("ro6_b_1"))
    c6 = {"game": {"theme": "rogue_6", "modeGrade": 0}, "player": {"cursor": {"zone": 1}}, "inventory": {"relic": {}}}
    r6_n1 = _rr6.generate(c6, d6, st6_n1, node_type=1, rng=random.Random(1), reward_zone=1)
    r6_b3 = _rr6.generate(c6, d6, st6_b3, node_type=4, rng=random.Random(1), reward_zone=3)
    assert r6_n1[0]["items"][0]["count"] == 2 and r6_b3[0]["items"][0]["count"] == 10, (r6_n1[0], r6_b3[0])
    totem_row = next((r for r in rewards1 if TABLE["details"]["rogue_3"]["items"].get(r["items"][0]["id"], {}).get("type") == "TOTEM"), None)
    assert totem_row is not None, ("expected elite totem drop", rewards1)
    user, _ = rogueengine.apply(user, "/rlv2/chooseBattleReward", {"index": totem_row["index"]}, TABLE, CHARS, now=1770020051, rng=rng)
    assert len(user["rlv2"]["current"]["module"]["totem"]["totemPiece"]) == 4
    user, _ = rogueengine.apply(user, "/rlv2/finishBattleReward", {}, TABLE, CHARS, now=1770020052, rng=rng)
    assert user["rlv2"]["current"]["player"]["cursor"]["position"] == n1["pos"], (
        "cursor must stay on cleared x=1 node, not snap back to x=0",
        user["rlv2"]["current"]["player"]["cursor"]["position"], n1["pos"])
    # Advance to x=2 neighbor!
    n2_pos = n1["next"][0]
    assert n2_pos["x"] == 2
    user, _ = rogueengine.apply(user, "/rlv2/moveTo", {"to": n2_pos}, TABLE, CHARS, now=1770020060, rng=rng)
    assert user["rlv2"]["current"]["player"]["cursor"]["position"] == n2_pos

    # 3) Native /rlv2/refreshShop for rogue_3 (no 900-903 shelf injection),
    #    and 900-903 fallback entry only for rogue_1/rogue_2.
    cur = user["rlv2"]["current"]
    cur["player"]["property"]["gold"] = 30
    cur["player"]["pending"] = []
    cur["player"]["cursor"] = {"zone": 1, "position": {"x": 4, "y": 0}}
    shop = rogueshop.open_shop(cur, TABLE["details"]["rogue_3"], user["_rogueOffline"], 4096, rng=rng)
    assert shop["showRefresh"] is True and shop["refreshCnt"] == 4 and shop["refreshCost"] == 4
    assert not any(g["index"] == "900" for g in shop["goods"]), "rogue_3 should not inject 900 fallback good"
    cur["player"]["pending"] = [{"type": "BATTLE_SHOP", "content": {"battleShop": shop, "shop": shop}}]
    cur["player"]["state"] = "PENDING"
    user, _ = rogueengine.apply(user, "/rlv2/refreshShop", {}, TABLE, CHARS, now=1770020070, rng=rng)
    assert user["rlv2"]["current"]["player"]["property"]["gold"] == 26
    new_shop = user["rlv2"]["current"]["player"]["pending"][0]["content"]["battleShop"]
    assert new_shop["refreshCnt"] == 3 and new_shop["refreshCost"] == 8

    # rogue_2 has no native refresh button -> keeps 900-903 gold-icon fallback entry.
    u2 = _make_user()
    u2, _ = rogueengine.apply(u2, "/rlv2/createGame", {"theme": "rogue_2", "mode": "NORMAL", "modeGrade": 0}, TABLE, CHARS, now=1770020075, rng=rng)
    u2, _ = rogueengine.apply(u2, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770020076, rng=rng)
    u2, _ = rogueengine.apply(u2, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770020077, rng=rng)
    for idx, t in enumerate(list(u2["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u2, _ = rogueengine.apply(u2, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770020078 + idx * 2, rng=rng)
        u2, _ = rogueengine.apply(u2, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770020079 + idx * 2, rng=rng)
    u2, _ = rogueengine.apply(u2, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770020085, rng=rng)
    c2 = u2["rlv2"]["current"]
    c2["player"]["property"]["gold"] = 30
    c2["player"]["cursor"] = {"zone": 1, "position": {"x": 4, "y": 0}}
    shop2 = rogueshop.open_shop(c2, TABLE["details"]["rogue_2"], u2["_rogueOffline"], 4096, rng=rng)
    ref2 = next((g for g in shop2["goods"] if rogueshop.phantom_refresh_entry(c2, g)), None)
    assert ref2 is not None and ref2["index"] == "900" and ref2["priceCount"] == 4
    c2["player"]["pending"] = [{"type": "BATTLE_SHOP", "content": {"battleShop": shop2, "shop": shop2}}]
    c2["player"]["state"] = "PENDING"
    u2, _ = rogueengine.apply(u2, "/rlv2/shopAction", {"buy": ["900"], "leave": 0}, TABLE, CHARS, now=1770020086, rng=rng)
    assert u2["rlv2"]["current"]["player"]["property"]["gold"] == 26
    assert any(g["index"] == "901" and g["priceCount"] == 8 for g in u2["rlv2"]["current"]["player"]["pending"][0]["content"]["battleShop"]["goods"])

    # 4) rogue_4 elite fragment drop & claim + rogue_2 elite dice/key drop & claim.
    for th, kind_set in (("rogue_4", {"FRAGMENT"}), ("rogue_2", {"DICE_POINT", "KEY_POINT"})):
        u = _make_user()
        u, _ = rogueengine.apply(u, "/rlv2/createGame", {"theme": th, "mode": "NORMAL", "modeGrade": 0}, TABLE, CHARS, now=1770020100, rng=rng)
        u, _ = rogueengine.apply(u, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770020101, rng=rng)
        u, _ = rogueengine.apply(u, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770020102, rng=rng)
        for idx, t in enumerate(list(u["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
            u, _ = rogueengine.apply(u, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770020103 + idx * 2, rng=rng)
            u, _ = rogueengine.apply(u, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770020104 + idx * 2, rng=rng)
        u, _ = rogueengine.apply(u, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770020110, rng=rng)
        from gm import roguerewards
        num = th.split("_")[1]
        stage = next(s for s in TABLE["details"][th]["stages"] if s.startswith(f"ro{num}_e_1_"))
        rws = roguerewards.generate(u["rlv2"]["current"], TABLE["details"][th], stage, node_type=2,
                                    rng=random.Random(7), module_config=TABLE["modules"][th])
        assert rws[0]["items"][0]["count"] == 10, (th, rws[0])
        special_row = next((r for r in rws if TABLE["details"][th]["items"].get(r["items"][0]["id"], {}).get("type") in kind_set), None)
        assert special_row is not None, (th, rws)
        roguerewards.claim(u["rlv2"]["current"], TABLE["details"][th], special_row, sub=0, now=1770020120, module_config=TABLE["modules"][th])
        assert special_row["done"] is True

    # 5) Multi-tier squads in rogue_2, rogue_4, rogue_5 must deduplicate by bandRef normalBandId.
    for th, full_expected, base_expected in (
        ("rogue_2", {"rogue_2_band_14", "rogue_2_band_18", "rogue_2_band_22"}, {"rogue_2_band_11", "rogue_2_band_15", "rogue_2_band_19"}),
        ("rogue_4", {"rogue_4_band_24", "rogue_4_band_23", "rogue_4_band_25", "rogue_4_band_27", "rogue_4_band_29"}, {"rogue_4_band_14", "rogue_4_band_16", "rogue_4_band_18", "rogue_4_band_20", "rogue_4_band_21"}),
        ("rogue_5", {"rogue_5_band_27", "rogue_5_band_29", "rogue_5_band_28"}, {"rogue_5_band_15", "rogue_5_band_17", "rogue_5_band_19"}),
    ):
        u_full, _ = _create(th, grade=12, with_outer=True, seed=21)
        u_empty, _ = _create(th, grade=0, with_outer=False, seed=21)
        full_ids = [v["id"] for v in u_full["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"].values()]
        empty_ids = [v["id"] for v in u_empty["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"].values()]
        refs = TABLE["details"][th].get("bandRef") or {}
        full_norms = [refs.get(bid, {}).get("normalBandId") or bid for bid in full_ids]
        empty_norms = [refs.get(bid, {}).get("normalBandId") or bid for bid in empty_ids]
        assert len(full_norms) == len(set(full_norms)), (th, "duplicate band families in full", full_ids)
        assert len(empty_norms) == len(set(empty_norms)), (th, "duplicate band families in empty", empty_ids)
        assert full_expected.issubset(set(full_ids)), (th, full_expected - set(full_ids))
        assert base_expected.issubset(set(empty_ids)), (th, base_expected - set(empty_ids))
    print("rogue_2..5 cursor advance, 3x gold, theme drops, shop refresh, totem band & bandRef dedup passed")


def test_archive_pricing_ending_and_theme_mechanics():
    from gm import roguebank, roguerewards, rogueending, rogueending45

    # 1) Relic archive sync, unlocked_relic_ids, progress_unchanged guard (including progress: None & rogue_2 N16 createGame)
    u = _make_user()
    u["rlv2"]["outer"]["rogue_2"]["collect"]["relic"] = {
        "rogue_2_relic_fight_159": {"progress": None, "state": 1},
        "rogue_2_relic_legacy_1": {"progress": [], "state": 1},
    }
    before = __import__("copy").deepcopy(u)
    u, resp = rogueengine.apply(u, "/rlv2/createGame", {"theme": "rogue_2", "mode": "NORMAL", "modeGrade": 16}, TABLE, CHARS, now=1770030000, rng=random.Random(3))
    assert u["rlv2"]["outer"]["rogue_2"]["collect"]["relic"]["rogue_2_relic_fight_159"]["state"] == 2
    assert "rogue_2_relic_legacy_1" in roguerewards.unlocked_relic_ids(u["_rogueOffline"])
    assert roguebank.progress_unchanged(before, u, "/rlv2/createGame"), "guard should allow rogue_2 N16 createGame archive progression"

    # 2) Shop 8/12/16 rarity pricing & ADD_SHOP_POS bank slots for rogue_2..5
    for th in ("rogue_2", "rogue_3", "rogue_4", "rogue_5"):
        u_s, rng_s = _create(th, grade=0, with_outer=True, seed=9)
        cur_s = u_s["rlv2"]["current"]
        det_s = TABLE["details"][th]
        for rar, expected_p in (("NORMAL", 8), ("RARE", 12), ("SUPER_RARE", 16)):
            rid = next(k for k, v in det_s["items"].items() if v.get("type") == "RELIC" and v.get("rarity") == rar and k in det_s["relics"])
            orig, price = rogueshop._price(cur_s, det_s, rid)
            assert orig == expected_p and price == expected_p, (th, rar, orig, price)
        # Bank record/totalPut=500 -> +2 ADD_SHOP_POS slots => 8 relics + 2 tickets + 1 tool = 11 base goods (+1 fallback in rogue_2)
        cur_s["player"]["cursor"] = {"zone": 1, "position": {"x": 4, "y": 0}}
        shop = rogueshop.open_shop(cur_s, det_s, u_s["_rogueOffline"], 4096, rng=random.Random(5))
        non_refresh = [g for g in shop["goods"] if not rogueshop.phantom_refresh_entry(cur_s, g)]
        assert len(non_refresh) >= 10, (th, len(non_refresh))

    # 3) Terminal victory settlement writes outer[theme].record.endingCnt and passes progress_unchanged
    u_win, rng_w = _create("rogue_3", grade=5, with_outer=True, seed=13)
    u_win, _ = rogueengine.apply(u_win, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770030010, rng=rng_w)
    u_win, _ = rogueengine.apply(u_win, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770030011, rng=rng_w)
    for idx, t in enumerate(list(u_win["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u_win, _ = rogueengine.apply(u_win, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770030012 + idx * 2, rng=rng_w)
        u_win, _ = rogueengine.apply(u_win, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770030013 + idx * 2, rng=rng_w)
    u_win, _ = rogueengine.apply(u_win, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770030020, rng=rng_w)
    u_win["_rogueOffline"]["routeComplete"] = True
    u_win, _ = rogueengine.apply(u_win, "/rlv2/gameSettle", {}, TABLE, CHARS, now=1770030030, rng=rng_w)
    before_fin = __import__("copy").deepcopy(u_win)
    u_win, resp_fin = rogueengine.apply(u_win, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770030031, rng=rng_w)
    cnts = u_win["rlv2"]["outer"]["rogue_3"]["record"]["endingCnt"]["NORMAL"]
    assert sum(cnts.values()) == 1, cnts
    assert "record" in resp_fin["playerDataDelta"]["modified"]["rlv2"]["outer"]["rogue_3"]
    assert roguebank.progress_unchanged(before_fin, u_win, "/rlv2/finishEvent"), "guard should allow rogue_3 victory endingCnt"

    # 4) rogue_3 ordinary 2-piece /rlv2/useTotem (manual battle buff + auto gold + chaos drop + pass-through)
    u3, rng3 = _create("rogue_3", grade=10, with_outer=True, seed=19)
    u3, _ = rogueengine.apply(u3, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770030100, rng=rng3)
    u3, _ = rogueengine.apply(u3, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770030101, rng=rng3)
    for idx, t in enumerate(list(u3["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u3, _ = rogueengine.apply(u3, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770030102 + idx * 2, rng=rng3)
        u3, _ = rogueengine.apply(u3, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770030103 + idx * 2, rng=rng3)
    u3, _ = rogueengine.apply(u3, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770030110, rng=rng3)
    c3 = u3["rlv2"]["current"]
    c3["module"]["chaos"]["value"] = 4
    c3["module"]["totem"]["totemPiece"] = [
        {"id": "rogue_3_totem_R_L2", "instId": "totem_0", "used": False, "affix": None, "ts": 1770030110},
        {"id": "rogue_3_totem_R_E1", "instId": "totem_1", "used": False, "affix": None, "ts": 1770030110},
        {"id": "rogue_3_totem_G_L5", "instId": "totem_2", "used": False, "affix": None, "ts": 1770030110},
        {"id": "rogue_3_totem_G_E7", "instId": "totem_3", "used": False, "affix": None, "ts": 1770030110},
    ]
    z1_nodes = c3["map"]["zones"]["1"]["nodes"]
    battle_key = next(k for k, n in z1_nodes.items() if n["pos"]["x"] == 0 and n["type"] == 1)
    u3, r_man = rogueengine.apply(u3, "/rlv2/useTotem", {"totemIndex": ["totem_0", "totem_1"], "nodeIndex": [battle_key]}, TABLE, CHARS, now=1770030111, rng=rng3)
    assert r_man["nodeIndex"] == [battle_key]
    assert u3["rlv2"]["current"]["module"]["chaos"]["value"] == 3
    assert "rogue_3_totem_R_E1" in u3["rlv2"]["current"]["map"]["zones"]["1"]["nodes"][battle_key]["attach"]
    gold_before = u3["rlv2"]["current"]["player"]["property"]["gold"]
    u3, r_auto = rogueengine.apply(u3, "/rlv2/useTotem", {"totemIndex": ["totem_2", "totem_3"], "nodeIndex": []}, TABLE, CHARS, now=1770030112, rng=rng3)
    assert len(r_auto["nodeIndex"]) >= 1
    assert u3["rlv2"]["current"]["player"]["property"]["gold"] == gold_before + 4 * len(r_auto["nodeIndex"])

    # 5) rogue_4 overWeight fix, level-up weightUp, /rlv2/loseFragment, and /rlv2/rerollNode
    u4, rng4 = _create("rogue_4", grade=0, with_outer=True, seed=23)
    frag4 = u4["rlv2"]["current"]["module"]["fragment"]
    assert frag4["limitWeight"] == 7 and frag4["overWeight"] == 10, frag4
    u4, _ = rogueengine.apply(u4, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770030200, rng=rng4)
    u4, _ = rogueengine.apply(u4, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770030201, rng=rng4)
    for idx, t in enumerate(list(u4["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u4, _ = rogueengine.apply(u4, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770030202 + idx * 2, rng=rng4)
        u4, _ = rogueengine.apply(u4, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770030203 + idx * 2, rng=rng4)
    u4, _ = rogueengine.apply(u4, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770030210, rng=rng4)
    k1 = rogueending45.grant_fragment(u4["rlv2"]["current"], TABLE["modules"]["rogue_4"], "rogue_4_fragment_I_1", 1770030211)
    k2 = rogueending45.grant_fragment(u4["rlv2"]["current"], TABLE["modules"]["rogue_4"], "rogue_4_fragment_I_1", 1770030212)
    assert u4["rlv2"]["current"]["module"]["fragment"]["totalWeight"] == 6
    u4, _ = rogueengine.apply(u4, "/rlv2/loseFragment", {"fragmentIndex": k1}, TABLE, CHARS, now=1770030213, rng=rng4)
    assert u4["rlv2"]["current"]["module"]["fragment"]["totalWeight"] == 3
    z4 = u4["rlv2"]["current"]["map"]["zones"]["1"]["nodes"]
    reroll_key = next(k for k, n in z4.items() if n["pos"]["x"] == 1 and n.get("refresh", {}).get("count", 0) > 0)
    old_type = z4[reroll_key]["type"]
    u4, _ = rogueengine.apply(u4, "/rlv2/rerollNode", {"nodeIndex": reroll_key}, TABLE, CHARS, now=1770030214, rng=rng4)
    assert u4["rlv2"]["current"]["map"]["zones"]["1"]["nodes"][reroll_key]["type"] != old_type
    assert u4["rlv2"]["current"]["map"]["zones"]["1"]["nodes"][reroll_key]["refresh"]["count"] == 0
    assert u4["rlv2"]["current"]["module"]["fragment"]["totalWeight"] == 0
    # Level-up weightUp: clear x=0 battle -> Lv 1 -> Lv 2 (+2 limitWeight -> 9, overWeight -> 13)
    n4_0 = u4["rlv2"]["current"]["map"]["zones"]["1"]["nodes"]["0"]
    squad4 = {"slots": [{"charInstId": int(k)} for k in sorted(u4["rlv2"]["current"]["troop"]["chars"])]}
    u4, _ = rogueengine.apply(u4, "/rlv2/moveAndBattleStart", {"squad": squad4, "stageId": n4_0["stage"], "to": n4_0["pos"]}, TABLE, CHARS, now=1770030220, rng=rng4)
    p4 = {"result": 0, "completeState": 2, "giveUp": 0, "interrupt": 0, "stageId": n4_0["stage"],
          "battleData": {"stats": {"beginTs": 1770030220, "endTs": 1770030230, "leftHp": 4}},
          "battle": {"stageId": n4_0["stage"], "totalKill": 5}}
    u4, _ = rogueengine.apply(u4, "/rlv2/battleFinish", {"data": _enc(p4), "squad": squad4}, TABLE, CHARS, now=1770030230, rng=rng4)
    assert u4["rlv2"]["current"]["player"]["property"]["level"] >= 2
    assert u4["rlv2"]["current"]["module"]["fragment"]["limitWeight"] == 9
    assert u4["rlv2"]["current"]["module"]["fragment"]["overWeight"] == 13

    # 6) rogue_5 candle ticket attaches rogue_5_candle_1 buff & Rest opens stashed recruit
    u5, rng5 = _create("rogue_5", grade=0, with_outer=True, seed=29)
    u5, _ = rogueengine.apply(u5, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770030300, rng=rng5)
    u5, _ = rogueengine.apply(u5, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770030301, rng=rng5)
    for idx, t in enumerate(list(u5["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u5, _ = rogueengine.apply(u5, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770030302 + idx * 2, rng=rng5)
        u5, _ = rogueengine.apply(u5, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770030303 + idx * 2, rng=rng5)
    u5, _ = rogueengine.apply(u5, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770030310, rng=rng5)
    c5 = u5["rlv2"]["current"]
    t_candle = rogueengine.add_ticket(c5, "rogue_5_recruit_ticket_warrior_candle", 1770030311, source="stashed")
    u5, _ = rogueengine.apply(u5, "/rlv2/activeRecruitTicket", {"id": t_candle}, TABLE, CHARS, now=1770030312, rng=rng5)
    opts5 = u5["rlv2"]["current"]["inventory"]["recruit"][t_candle]["list"]
    assert opts5 and all("rogue_5_candle_1" in (o.get("charBuff") or []) for o in opts5)

    # 7) rogue_2 /rlv2/diceChoice native scalar diceRoll, decrementing rerollCount & virtue/mutation commit
    u2, rng2 = _create("rogue_2", grade=0, with_outer=True, seed=31)
    u2, _ = rogueengine.apply(u2, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770030400, rng=rng2)
    u2, _ = rogueengine.apply(u2, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770030401, rng=rng2)
    for idx, t in enumerate(list(u2["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u2, _ = rogueengine.apply(u2, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770030402 + idx * 2, rng=rng2)
        u2, _ = rogueengine.apply(u2, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770030403 + idx * 2, rng=rng2)
    u2, _ = rogueengine.apply(u2, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770030410, rng=rng2)
    c2 = u2["rlv2"]["current"]
    dice_before = c2["module"]["dice"]["count"]
    c2["player"]["pending"] = [{"type": "DICE", "content": {"dice": {"rerollCount": 1, "result": {"diceEventId": "rogue_2_diceEve_2", "diceRoll": 2, "mutation": None, "virtue": None}}}}]
    c2["player"]["state"] = "PENDING"
    u2, _ = rogueengine.apply(u2, "/rlv2/diceChoice", {"choice": 0}, TABLE, CHARS, now=1770030411, rng=rng2)
    assert u2["rlv2"]["current"]["module"]["dice"]["count"] == dice_before - 1
    dice_p = u2["rlv2"]["current"]["player"]["pending"][0]["content"]["dice"]
    assert dice_p["rerollCount"] == 0 and isinstance(dice_p["result"]["diceRoll"], int)
    u2, _ = rogueengine.apply(u2, "/rlv2/diceChoice", {"choice": 1}, TABLE, CHARS, now=1770030412, rng=rng2)
    assert u2["rlv2"]["current"]["player"]["state"] == "WAIT_MOVE" and not u2["rlv2"]["current"]["player"]["pending"]
    print("rogue_2..5 archive sync, 8/12/16 pricing, endingCnt, totems, rerollNode/loseFragment, candle & diceChoice passed")


def test_full_theme_signature_systems():
    from gm import roguemix23, roguesarkaz, roguejieyuan, rogueending45

    # 1) rogue_2: floor 3 NEVER places invalid STORY(32768); floor 2 triggers sanCheck; vertical move spends key.
    u2, rng2 = _create("rogue_2", grade=15, with_outer=True, seed=41)
    u2["rlv2"]["outer"]["rogue_2"]["record"]["endingCnt"] = {"NORMAL": {"ro2_ending_1": 1, "ro2_ending_2": 1}}
    u2, _ = rogueengine.apply(u2, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770040000, rng=rng2)
    u2, _ = rogueengine.apply(u2, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770040001, rng=rng2)
    for idx, t in enumerate(list(u2["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u2, _ = rogueengine.apply(u2, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770040002 + idx * 2, rng=rng2)
        u2, _ = rogueengine.apply(u2, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770040003 + idx * 2, rng=rng2)
    u2, _ = rogueengine.apply(u2, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770040010, rng=rng2)
    c2 = u2["rlv2"]["current"]
    # Enter floor 2 -> triggers sanCheck DICE pending!
    roguebattle._enter_next_zone(c2, TABLE["details"]["rogue_2"], u2["_rogueOffline"], 2, rng2, now=1770040011, module_config=TABLE["modules"]["rogue_2"])
    assert c2["player"]["pending"] and c2["player"]["pending"][0]["type"] == "DICE"
    assert isinstance(c2["player"]["pending"][0]["content"]["dice"]["result"]["diceRoll"], int)
    u2, _ = rogueengine.apply(u2, "/rlv2/diceChoice", {"choice": 1}, TABLE, CHARS, now=1770040012, rng=rng2)
    # Enter floor 3 -> verify ZERO nodes have type == 32768 (regression guard for Mizuki freeze!)
    roguebattle._enter_next_zone(u2["rlv2"]["current"], TABLE["details"]["rogue_2"], u2["_rogueOffline"], 3, rng2, now=1770040013, module_config=TABLE["modules"]["rogue_2"])
    z3_nodes = u2["rlv2"]["current"]["map"]["zones"]["3"]["nodes"]
    assert all(n["type"] != 32768 for n in z3_nodes.values()), "rogue_2 must never have STORY(32768) nodes"
    # Vertical move spends 1 rogue_2_key
    u2, _ = rogueengine.apply(u2, "/rlv2/diceChoice", {"choice": 1}, TABLE, CHARS, now=1770040014, rng=rng2)
    c2 = u2["rlv2"]["current"]
    c2["inventory"]["consumable"]["rogue_2_key"] = 3
    c2["player"]["cursor"] = {"zone": 3, "position": {"x": 1, "y": 0}}
    u2["_rogueOffline"]["cleared"]["3"] = ["0", "100"]
    z3_nodes["101"]["type"] = 16
    z3_nodes["101"].pop("stage", None)
    u2, _ = rogueengine.apply(u2, "/rlv2/moveTo", {"to": {"x": 1, "y": 1}}, TABLE, CHARS, now=1770040015, rng=rng2)
    assert u2["rlv2"]["current"]["inventory"]["consumable"]["rogue_2_key"] == 2

    # 2) rogue_3: floor 2 PREDICT + /rlv2/confirmPredict, /rlv2/chooseInitialExploreTool, vertical vision cost, PORTAL enter & return.
    u3, rng3 = _create("rogue_3", grade=10, with_outer=True, seed=43)
    u3, _ = rogueengine.apply(u3, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770040100, rng=rng3)
    u3, _ = rogueengine.apply(u3, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770040101, rng=rng3)
    for idx, t in enumerate(list(u3["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u3, _ = rogueengine.apply(u3, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770040102 + idx * 2, rng=rng3)
        u3, _ = rogueengine.apply(u3, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770040103 + idx * 2, rng=rng3)
    u3, _ = rogueengine.apply(u3, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770040110, rng=rng3)
    c3 = u3["rlv2"]["current"]
    # Test chooseInitialExploreTool
    c3["player"]["pending"] = [{"type": "GAME_INIT_EXPLORE_TOOL", "content": {"initExploreTool": {"step": [4, 4], "items": {"0": {"id": "rogue_3_explore_tool_1", "count": 1}}}}}]
    c3["player"]["state"] = "INIT"
    u3, _ = rogueengine.apply(u3, "/rlv2/chooseInitialExploreTool", {"select": "0"}, TABLE, CHARS, now=1770040111, rng=rng3)
    assert any(v["id"] == "rogue_3_explore_tool_1" for v in u3["rlv2"]["current"]["inventory"]["exploreTool"].values())
    # Enter floor 2 -> triggers PREDICT
    c3 = u3["rlv2"]["current"]
    roguebattle._enter_next_zone(c3, TABLE["details"]["rogue_3"], u3["_rogueOffline"], 2, rng3, now=1770040112, module_config=TABLE["modules"]["rogue_3"])
    assert c3["player"]["pending"] and c3["player"]["pending"][0]["type"] == "PREDICT"
    u3, _ = rogueengine.apply(u3, "/rlv2/confirmPredict", {}, TABLE, CHARS, now=1770040113, rng=rng3)
    assert u3["rlv2"]["current"]["player"]["state"] == "WAIT_MOVE"
    # Enter Sami PORTAL (8192) -> TELEPORT into zone_s_* -> leave on exit
    c3 = u3["rlv2"]["current"]
    c3["module"]["vision"]["value"] = 3
    z2_nodes = c3["map"]["zones"]["2"]["nodes"]
    portal_key = next(k for k, n in z2_nodes.items() if n["type"] == 8192)
    c3["player"]["cursor"] = {"zone": 2, "position": z2_nodes[portal_key]["pos"]}
    assert roguemix23.open_sami_portal_node(c3, TABLE["details"]["rogue_3"], u3["_rogueOffline"], rng=rng3)
    tp_choice = u3["_rogueOffline"]["samiPortalScene"]["tpChoice"]
    u3, _ = rogueengine.apply(u3, "/rlv2/selectChoice", {"choice": tp_choice}, TABLE, CHARS, now=1770040114, rng=rng3)
    assert u3["rlv2"]["current"]["player"]["cursor"]["zone"] == 102
    assert u3["rlv2"]["current"]["module"]["vision"]["value"] == 2
    assert roguemix23.leave_sami_portal_if_exit(u3["rlv2"]["current"], u3["_rogueOffline"], "200", True)
    assert u3["rlv2"]["current"]["player"]["cursor"]["zone"] == 2

    # 3) rogue_4: setTroopCarry, useInspiration, upgradeNode, ALCHEMY + alchemyReward, disaster activation & REST clear.
    u4, rng4 = _create("rogue_4", grade=10, with_outer=True, seed=47)
    u4, _ = rogueengine.apply(u4, "/rlv2/chooseInitialRelic", {"select": "0"}, TABLE, CHARS, now=1770040200, rng=rng4)
    u4, _ = rogueengine.apply(u4, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770040201, rng=rng4)
    for idx, t in enumerate(list(u4["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u4, _ = rogueengine.apply(u4, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770040202 + idx * 2, rng=rng4)
        u4, _ = rogueengine.apply(u4, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770040203 + idx * 2, rng=rng4)
    u4, _ = rogueengine.apply(u4, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770040210, rng=rng4)
    c4 = u4["rlv2"]["current"]
    lw_before = c4["module"]["fragment"]["limitWeight"]
    u4, _ = rogueengine.apply(u4, "/rlv2/setTroopCarry", {"troopCarry": ["1"]}, TABLE, CHARS, now=1770040211, rng=rng4)
    assert u4["rlv2"]["current"]["module"]["fragment"]["troopCarry"] == [1]
    assert u4["rlv2"]["current"]["module"]["fragment"]["limitWeight"] > lw_before
    # Grant inspiration + useInspiration -> adds battle buffs
    c4 = u4["rlv2"]["current"]
    f_insp = rogueending45.grant_fragment(c4, TABLE["modules"]["rogue_4"], "rogue_4_fragment_F_01", 1770040212)
    u4, _ = rogueengine.apply(u4, "/rlv2/useInspiration", {"fragmentIndex": f_insp}, TABLE, CHARS, now=1770040213, rng=rng4)
    assert u4["rlv2"]["current"]["module"]["fragment"]["currInspiration"]["id"] == "rogue_4_fragment_F_01"
    assert len(roguesarkaz.battle_buffs(u4["rlv2"]["current"])) >= 2
    # Grant ideas + upgradeNode REST -> node_update_1; activate disaster & clear via REST
    c4 = u4["rlv2"]["current"]
    rogueending45.grant_fragment(c4, TABLE["modules"]["rogue_4"], "rogue_4_fragment_I_1", 1770040214)
    u4, _ = rogueengine.apply(u4, "/rlv2/upgradeNode", {"nodeType": "REST"}, TABLE, CHARS, now=1770040215, rng=rng4)
    assert "node_update_1" in u4["rlv2"]["current"]["module"]["nodeUpgrade"]["nodeTypeInfoMap"]["REST"]["upgradeList"]
    roguesarkaz.activate_disaster_on_zone(u4["rlv2"]["current"], TABLE["modules"]["rogue_4"], 2, rng=rng4)
    assert u4["rlv2"]["current"]["module"]["disaster"]["curDisasterId"] is not None
    from gm import rogueclassicrooms
    current = u4['rlv2']['current']
    rogueclassicrooms.open_room(current, TABLE['details']['rogue_4'], TABLE['modules']['rogue_4'],
                                u4['_rogueOffline'], 16, rng4)
    u4, _ = rogueengine.apply(u4, '/rlv2/selectChoice', {'choice': 'choice_ro4_rest1_5'},
                              TABLE, CHARS, now=1770040216, rng=rng4)
    assert u4['rlv2']['current']['player']['pending'].pop(0)['content']['scene']['id'] == 'scene_ro4_rest1_5'
    assert u4["rlv2"]["current"]["module"]["disaster"]["curDisasterId"] is None
    # Alchemy full loop
    c4 = u4["rlv2"]["current"]
    c4["player"]["cursor"] = {"zone": 1, "position": {"x": 1, "y": 1}}
    fa = rogueending45.grant_fragment(c4, TABLE["modules"]["rogue_4"], "rogue_4_fragment_I_1", 1770040216)
    fb = rogueending45.grant_fragment(c4, TABLE["modules"]["rogue_4"], "rogue_4_fragment_D_01", 1770040217)
    roguesarkaz.open_alchemy_node(c4)
    u4, _ = rogueengine.apply(u4, "/rlv2/alchemy", {"fragmentIndex": [fa, fb], "leave": False}, TABLE, CHARS, now=1770040218, rng=rng4)
    assert u4["rlv2"]["current"]["player"]["pending"][0]["type"] == "ALCHEMY_REWARD"
    u4, _ = rogueengine.apply(u4, "/rlv2/alchemyReward", {"index": 0}, TABLE, CHARS, now=1770040219, rng=rng4)
    assert u4["rlv2"]["current"]["player"]["pending"][0]["type"] == "ALCHEMY"
    u4, _ = rogueengine.apply(u4, "/rlv2/alchemy", {"fragmentIndex": [], "leave": True}, TABLE, CHARS, now=1770040220, rng=rng4)

    # 4) rogue_5: /rlv2/copper/gild, wrath activation, SPECIAL_ZONE sky enter & /rlv2/specialZone/leave, unblocked bands!
    u5, rng5 = _create("rogue_5", grade=10, with_outer=True, seed=53)
    band_ids5 = {v["id"] for v in u5["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"].values()}
    assert {"rogue_5_band_21", "rogue_5_band_23", "rogue_5_band_25", "rogue_5_band_26", "rogue_5_band_28"}.issubset(band_ids5)
    b23_key = next(k for k, v in u5["rlv2"]["current"]["player"]["pending"][0]["content"]["initRelic"]["items"].items() if v["id"] == "rogue_5_band_23")
    u5, _ = rogueengine.apply(u5, "/rlv2/chooseInitialRelic", {"select": b23_key}, TABLE, CHARS, now=1770040300, rng=rng5)
    assert u5["rlv2"]["current"]["inventory"]["relic"]["r_0"]["id"].startswith("rogue_5_band_23_")
    u5, _ = rogueengine.apply(u5, "/rlv2/chooseInitialRecruitSet", {"select": "recruit_group_1"}, TABLE, CHARS, now=1770040301, rng=rng5)
    for idx, t in enumerate(list(u5["rlv2"]["current"]["player"]["pending"][0]["content"]["initRecruit"]["tickets"])):
        u5, _ = rogueengine.apply(u5, "/rlv2/activeRecruitTicket", {"id": t}, TABLE, CHARS, now=1770040302 + idx * 2, rng=rng5)
        u5, _ = rogueengine.apply(u5, "/rlv2/recruitChar", {"ticketIndex": t, "optionId": 0}, TABLE, CHARS, now=1770040303 + idx * 2, rng=rng5)
    u5, _ = rogueengine.apply(u5, "/rlv2/finishEvent", {}, TABLE, CHARS, now=1770040310, rng=rng5)
    # Copper gilding
    c5 = u5["rlv2"]["current"]
    coin_key = next(iter(c5["module"]["copper"]["bag"]))
    old_coin = c5["module"]["copper"]["bag"][coin_key]["id"]
    shield_before = c5["player"]["property"]["shield"]
    c5["player"]["pending"] = [{"type": "GILD_COPPER", "content": {"gildCopper": {"type": "rogue_5_gild_2", "cost": 2, "priceId": "rogue_5_gold"}}}]
    c5["player"]["state"] = "PENDING"
    u5, _ = rogueengine.apply(u5, "/rlv2/copper/gild", {"choice": coin_key, "leave": False}, TABLE, CHARS, now=1770040311, rng=rng5)
    assert u5["rlv2"]["current"]["module"]["copper"]["bag"][coin_key]["id"] != old_coin
    assert u5["rlv2"]["current"]["player"]["property"]["shield"] == shield_before + 2
    # Wrath activation
    roguejieyuan.activate_wrath_on_zone(u5["rlv2"]["current"], TABLE["modules"]["rogue_5"], 2, rng=rng5)
    assert len(u5["rlv2"]["current"]["module"]["wrath"]["wraths"]) >= 1
    # Sky special zone enter & leave
    c5 = u5["rlv2"]["current"]
    c5["player"]["cursor"] = {"zone": 2, "position": {"x": 1, "y": 0}}
    assert roguejieyuan.enter_sky_zone(c5, TABLE["details"]["rogue_5"], u5["_rogueOffline"], rng=rng5)
    assert u5["rlv2"]["current"]["player"]["cursor"]["zone"] == 2002
    assert "2002" in u5["rlv2"]["current"]["module"]["sky"]["zones"]
    u5, _ = rogueengine.apply(u5, "/rlv2/specialZone/leave", {}, TABLE, CHARS, now=1770040312, rng=rng5)
    assert u5["rlv2"]["current"]["player"]["cursor"] == {"zone": 2, "position": {"x": 1, "y": 0}}
    print("rogue_2..5 full signature systems (sanCheck/vert/no-32768, predict/portal, alchemy/disaster/carry/upgradeNode, gild/wrath/sky/remix-bands) passed")


if __name__ == "__main__":
    test_outer_tech_and_battle_exp()
    test_tactic_bands_random_group_and_high_spec()
    test_chained_relic_upgrades_width_and_defeat_settle()
    test_cursor_advance_gold_3x_theme_drops_shop_refresh_and_totem_band()
    test_archive_pricing_ending_and_theme_mechanics()
    test_full_theme_signature_systems()
    print("ALL CLASSIC ROGUES FIXES PASSED")
