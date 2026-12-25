"""Pure, table-bounded defaults for existing roguelike topic save structures.

Only unlocks development nodes and NORMAL difficulty selections. Run state,
collections, battle-pass rewards and completion records are never synthesized.
Call after normal account initialization, then persist under the caller's usual
account lock and full pre-write backup. This module performs no IO.
"""
from copy import deepcopy


def apply_outer_action(user, table, path, body):
    data = user.get('rlv2') or {}
    outer = data.get('outer') or {}
    pin = path == '/rlv2/setPinned'
    theme = body.get('id' if pin else 'theme')
    if (not isinstance(theme, str) or theme not in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
            or theme not in table['details'] or theme not in outer):
        raise ValueError('主题未开放')
    if pin:
        data['pinned'] = theme
        return {'pinned': theme}
    node_id = body.get('buff')
    custom = table['customizeData'][theme]
    nodes = (custom.get('commonDevelopment') or custom)['developments']
    node = nodes.get(node_id) if isinstance(node_id, str) else None
    if not node or node.get('nodeType') == 'DIFFICULTY' or node.get('buffId') != node_id:
        raise ValueError('该节点不能手动解锁')
    buff = outer[theme].get('buff') or {}
    owned, spent, cost = buff.get('pointOwned'), buff.get('pointCost'), node.get('tokenCost')
    unlocked = buff.get('unlocked')
    if (not isinstance(unlocked, dict) or unlocked.get(node_id) not in (None, 0)
            or any(type(value) is not int or value < 0 for value in (owned, spent, cost))
            or spent + cost > owned):
        raise ValueError('节点已解锁或科技点不足')
    if any(unlocked.get(front) != 1 for front in node['frontNodeId']):
        raise ValueError('前置节点未解锁')
    unlocked[node_id] = 1
    buff['pointCost'] = spent + cost
    return {'outer': {theme: {'buff': {'pointCost': spent + cost, 'unlocked': {node_id: 1}}}}}


def empty_outer() -> dict:
    """Empty OuterData using metadata type indices and existing save shapes.

    No rewards, collections, records or runs are copied from another theme.
    """
    collections = {key: {} for key in (
        "band", "relic", "capsule", "activeTool", "mode", "modeGrade",
        "recruitSet", "bgm", "pic", "chatV2", "endbook", "buff", "chaos",
        "fragment", "disaster", "copper", "wrath", "scrap")}
    collections.update(totem={"totem": {}, "affix": {}},
                       nodeUpgrade={},
                       weather={"main": {}, "sub": {}})
    return {
        "bp": {"point": 0, "reward": {}},
        "buff": {"pointOwned": 0, "pointCost": 0, "unlocked": {}},
        "mission": {"updateId": "", "refresh": 0, "list": []},
        "collect": collections,
        "bank": {"show": False, "current": 0, "record": 0,
                 "totalPut": 0, "reward": {}},
        "record": {"last": 0, "stageCnt": {}, "bandCnt": {},
                   "bandGrade": {}, "history": [], "legacy": []},
        "monthTeam": {"reward": {}, "mission": {}},
        "challenge": {"reward": {}, "grade": {}, "collect": {}},
        "activity": {},
    }


def unlock_defaults(user: dict, topic_table: dict, max_grade: int = 18,
                    *, now_ts: int | None = None) -> tuple[dict, dict]:
    """Return a new user object and an audit summary, without mutating inputs."""
    if type(max_grade) is not int or max_grade < 0:
        raise ValueError("max_grade must be a nonnegative integer")
    result = deepcopy(user)
    outer = (result.get("rlv2") or {}).get("outer")
    if not isinstance(outer, dict):
        raise ValueError("roguelike outer data must be initialized first")
    report = {"themes": {}, "skipped": [], "created": [], "changed": False}
    details = topic_table.get("details", {})
    customizations = topic_table.get("customizeData", {})
    for theme, detail in details.items():
        if theme not in outer:
            start = (topic_table.get("topics", {}).get(theme) or {}).get("startTime")
            if now_ts is None or type(start) is not int or start > now_ts:
                report["skipped"].append(theme)
                continue
            outer[theme] = empty_outer()
            report["created"].append(theme)
        saved = outer[theme]
        if not isinstance(saved, dict):
            raise ValueError(f"{theme}: malformed topic save")
        before = deepcopy(saved)
        if detail.get('bankRewards'):
            from .roguebank import reconcile_rewards
            reconcile_rewards(saved.get('bank'), detail)
        custom = customizations.get(theme, {})
        nodes = custom.get("developments")
        if nodes is None:
            nodes = (custom.get("commonDevelopment") or {}).get("developments")
        if not isinstance(nodes, dict):
            raise ValueError(f"{theme}: missing development table")
        buff = saved.setdefault("buff", {})
        unlocked = buff.setdefault("unlocked", {})
        if not isinstance(unlocked, dict):
            raise ValueError(f"{theme}: malformed development state")
        total_cost = 0
        for node_id, node in nodes.items():
            cost = node.get("tokenCost")
            if type(cost) is not int or cost < 0:
                raise ValueError(f"{theme}/{node_id}: invalid development cost")
            total_cost += cost
            unlocked[node_id] = 1
        old_cost = buff.get("pointCost", 0)
        old_owned = buff.get("pointOwned", 0)
        if any(type(value) is not int or value < 0 for value in (old_cost, old_owned)):
            raise ValueError(f"{theme}: invalid development point balances")
        new_cost = max(old_cost, total_cost)
        buff["pointCost"] = new_cost
        # Grant only the difference, retaining any unspent points.
        buff["pointOwned"] = max(new_cost, old_owned + new_cost - old_cost)
        grades = sorted({entry["grade"] for entry in detail.get("difficulties", [])
                         if entry.get("modeDifficulty") == "NORMAL"
                         and type(entry.get("grade")) is int
                         and 0 <= entry["grade"] <= max_grade})
        collect = saved.setdefault("collect", {})
        mode = collect.setdefault("mode", {}).setdefault("NORMAL", {"state": 0})
        if type(mode.get("state")) is not int or mode["state"] not in (0, 1, 2):
            raise ValueError(f"{theme}: invalid NORMAL mode state")
        mode["state"] = max(mode["state"], 1)
        grade_states = collect.setdefault("modeGrade", {}).setdefault("NORMAL", {})
        for grade in grades:
            state = grade_states.setdefault(str(grade), {"state": 0})
            if type(state.get("state")) is not int or state["state"] not in (0, 1, 2):
                raise ValueError(f"{theme}/{grade}: invalid difficulty state")
            # 1 means UNLOCKED; never manufacture the USED (2) history marker.
            state["state"] = max(state["state"], 1)
        changed = saved != before
        report["themes"][theme] = {"nodes": len(nodes), "totalCost": total_cost,
                                   "grades": grades, "changed": changed}
        report["changed"] |= changed
    return result, report
