"""Pure, scoped mainline completion; no I/O, rewards, or account writes.

Reuse the stage entry shape from OpenDoctoratePy server/account.py, while
preserving existing records and excluding activity maps attached to main zones.
Tables are passed explicitly so callers can preview the exact diff and save it
through the existing account backup transaction.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy


MAINLINE_ZONE_TYPES = {"MAINLINE", "MAINLINE_ACTIVITY", "MAINLINE_RETRO"}
MAINLINE_STAGE_TYPES = {"MAIN", "SUB", "SPECIAL_STORY"}


def _object(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label}必须是对象")
    return value


def _at_least(value, minimum: int) -> int:
    return max(value, minimum) if type(value) is int else minimum


def mainline_stage_ids(stage_table: dict, zone_table: dict) -> list[str]:
    """Require explicit zone classification AND a mainline stage classification.

    SA/AF/SW event stages live in main_1..6 too, so zone prefixes alone are
    insufficient. Chapters 15+ use act*mainss zones and cannot be prefix-filtered.
    """
    stages = _object(_object(stage_table, "关卡表").get("stages"), "关卡定义")
    zones = _object(_object(zone_table, "区域表").get("zones"), "区域定义")
    zone_ids = {key for key, value in zones.items()
                if isinstance(value, dict) and value.get("type") in MAINLINE_ZONE_TYPES}
    if not zone_ids:
        raise ValueError("区域表没有明确主线区域，未进行任何修改")
    selected = []
    for key, value in stages.items():
        if not isinstance(value, dict):
            continue
        if (value.get("zoneId") in zone_ids
                and value.get("stageType") in MAINLINE_STAGE_TYPES):
            if not isinstance(key, str) or value.get("stageId") != key:
                raise ValueError("主线关卡编号配置不一致")
            selected.append(key)
    if not selected:
        raise ValueError("没有符合主线归属的关卡，未进行任何修改")
    return selected


def mark_mainline_cleared(user: dict, stage_table: dict, zone_table: dict,
                         chapter_table: dict, *, story_table: dict | None = None) -> tuple[dict, dict]:
    """Return a new user snapshot and audit report; never mutate supplied data.

    Mainline MAIN/SUB/SPECIAL_STORY stages, including all configured difficulty
    variants, become state >= 3 with at least one completion. Existing higher
    counters, replay data, practice state and extension fields remain intact.
    Mainline progression uses the newest configured chapter endpoint, not an
    id guessed from a chapter number. No rewards, flags for unrelated stories,
    missions, caches, operator state, activity state or inventory are granted.
    """
    _object(user, "账号")
    chapters = _object(chapter_table, "章节表")
    selected = mainline_stage_ids(stage_table, zone_table)
    selected_set = set(selected)
    definitions = stage_table["stages"]
    endpoints = []
    for key, chapter in chapters.items():
        if not isinstance(chapter, dict):
            raise ValueError("章节定义异常")
        endpoint = chapter.get("chapterEndStageId")
        index = chapter.get("chapterIndex")
        if endpoint in selected_set and type(index) is int:
            endpoints.append((index, key, endpoint))
    if not endpoints:
        raise ValueError("没有配置有效的主线章节终点")
    endpoints.sort()
    newest_endpoint = endpoints[-1][2]

    after = deepcopy(user)
    dungeon = after.setdefault("dungeon", {})
    _object(dungeon, "账号关卡数据")
    records = dungeon.setdefault("stages", {})
    _object(records, "账号关卡记录")
    zones = dungeon.setdefault("zones", {})
    _object(zones, "账号区域记录")
    status = after.setdefault("status", {})
    _object(status, "账号状态")

    created, changed = [], []
    zone_counts = Counter()
    stage_types = Counter()
    for stage_id in selected:
        old = records.get(stage_id)
        if old is not None:
            _object(old, f"关卡{stage_id}")
        entry = deepcopy(old) if old is not None else {}
        entry["stageId"] = stage_id
        entry["state"] = _at_least(entry.get("state"), 3)
        entry["completeTimes"] = _at_least(entry.get("completeTimes"), 1)
        entry["startTimes"] = _at_least(entry.get("startTimes"), entry["completeTimes"])
        # Never fabricate a replay. Preserve an explicit existing replay flag;
        # when absent, derive it only from actual saved battleReplay content.
        entry.setdefault("hasBattleReplay", int(bool(entry.get("battleReplay"))))
        entry.setdefault("noCostCnt", 0)
        entry.setdefault("practiceTimes", 0)
        records[stage_id] = entry
        if old is None:
            created.append(stage_id)
        if old != entry:
            changed.append(stage_id)
        zone_counts[definitions[stage_id]["zoneId"]] += entry["completeTimes"]
        stage_types[definitions[stage_id]["stageType"]] += 1

    # PlayerDungeon.zones is a map of PlayerZone{completeTimes}. Derive totals
    # solely from the selected mainline records; retain any larger old totals.
    changed_zones = []
    for zone_id, completed in zone_counts.items():
        previous = zones.get(zone_id)
        if previous is not None:
            _object(previous, f"区域{zone_id}")
        record = deepcopy(previous) if previous is not None else {}
        record["completeTimes"] = _at_least(record.get("completeTimes"), completed)
        zones[zone_id] = record
        if record != previous:
            changed_zones.append(zone_id)

    progress_before = status.get("mainStageProgress")
    status["mainStageProgress"] = newest_endpoint

    # Mainline stories are table-linked to the selected stages. Recording their
    # flags suppresses stale story gates without executing completedRewards or
    # the global guide/setProgress side effects of the story handler.
    marked_stories = []
    if story_table is not None:
        _object(story_table, "剧情表")
        flags = status.setdefault("flags", {})
        _object(flags, "剧情标记")
        for story_id, story in story_table.items():
            if not isinstance(story, dict) or not isinstance(story_id, str):
                continue
            trigger = story.get("trigger") or {}
            if (story_id.startswith("obt/main/") and not story.get("disabled")
                    and isinstance(trigger, dict) and not trigger.get("useRegex")
                    and trigger.get("key") in selected_set):
                old_flag = flags.get(story_id)
                flags[story_id] = _at_least(old_flag, 1)
                if flags[story_id] != old_flag:
                    marked_stories.append(story_id)

    report = {
        "selected": len(selected), "created": len(created), "changed": len(changed),
        "stageTypes": dict(stage_types), "zoneCount": len(zone_counts),
        "zoneTotals": dict(zone_counts), "changedZones": changed_zones,
        "chapterEndpoints": {key: endpoint for _, key, endpoint in endpoints},
        "mainStageProgressBefore": progress_before,
        "mainStageProgressAfter": newest_endpoint,
        "storiesMarked": len(marked_stories),
        "changedStageIds": changed, "createdStageIds": created,
        "changedTopLevel": [key for key in after if after.get(key) != user.get(key)],
        "rewardsGranted": False,
    }
    return after, report
