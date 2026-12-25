"""Evidence-based equipment mission counters; no database or network IO.

Call only after a successful /quest/battleFinish settlement. The caller must
persist progress and a unique settlement fingerprint atomically. An explicit,
server-validated battle-start roster is required; charList array positions are
not interpreted as ownership or assist markers.
"""
from copy import deepcopy
import hashlib
import json


def decrypt_data(data: str, login_status: int | str) -> dict:
    """Decode the actual client AES-CBC battle payload, validating padding."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if not isinstance(data, str) or len(data) % 32 or len(data) < 64:
        raise ValueError("invalid encrypted battle payload length")
    try:
        raw = bytes.fromhex(data)
    except ValueError as exc:
        raise ValueError("battle payload must be hexadecimal") from exc
    import os
    key = hashlib.md5((os.environ["ARK_BATTLE_PREFIX"] + str(login_status)).encode()).digest()
    decoder = Cipher(algorithms.AES(key), modes.CBC(raw[-16:])).decryptor()
    plain = decoder.update(raw[:-16]) + decoder.finalize()
    pad = plain[-1]
    if not 1 <= pad <= 16 or plain[-pad:] != bytes([pad]) * pad:
        raise ValueError("invalid battle payload padding")
    decoded = json.loads(plain[:-pad].decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError("battle payload is not an object")
    return decoded


def _positive(value):
    return value if type(value) is int and value > 0 else 0


def skill_cast_missions(equip_table: dict, known_char_ids=None) -> dict[str, tuple[str, str, int]]:
    """Return only table missions whose exact skill-cast counters are supported.

    The client aggregates ``skillTrigStats`` by (charId, skillId). We accept
    the observed four-field mission shape only when both operator fields agree,
    the target is a positive integer, and the IDs belong to the fixed roster
    table when that evidence is supplied. This deliberately excludes obsolete
    form IDs such as Amiya's ``char_1037_amiya3`` alias.
    """
    missions = equip_table.get("missionList") or {}
    if not isinstance(missions, dict):
        raise ValueError("equipment mission table must be a dictionary")
    allowed = None if known_char_ids is None else set(known_char_ids)
    result = {}
    for mission_id, definition in missions.items():
        if not isinstance(mission_id, str) or not isinstance(definition, dict):
            continue
        if definition.get("template") != "EquipmentSkillCast":
            continue
        params = definition.get("paramList")
        if not isinstance(params, list) or len(params) != 4:
            continue
        char_id, skill_id, raw_target, required_char_id = params
        if (not isinstance(char_id, str) or char_id != required_char_id
                or not isinstance(skill_id, str) or not skill_id
                or (allowed is not None and char_id not in allowed)):
            continue
        if type(raw_target) is int:
            target = raw_target
        elif isinstance(raw_target, str) and raw_target.isdecimal():
            target = int(raw_target)
        else:
            continue
        if target <= 0:
            continue
        result[mission_id] = (char_id, skill_id, target)
    return result


def replayable_mission_ids(equip_table: dict, known_char_ids=None) -> frozenset[str]:
    """Mission keys that the current tracker can safely return on settlement retry."""
    result = set(skill_cast_missions(equip_table, known_char_ids))
    special = (equip_table.get("missionList") or {}).get("uniequip_002_svrash_2")
    if (isinstance(special, dict)
            and special.get("template") == "EquipmentEventStageMore"
            and isinstance(special.get("paramList"), list)
            and len(special["paramList"]) == 5):
        result.add("uniequip_002_svrash_2")
    return frozenset(result)


def battle_start_mismatch(decoded: dict, context: dict) -> str | None:
    """Return why a finish does not belong to the saved battle-start context."""
    stage = decoded.get("stageId")
    if not isinstance(stage, str) or not stage or stage != context.get("stage_id"):
        return "stage_mismatch"
    stats = (decoded.get("battleData") or {}).get("stats") or {}
    begin, end = stats.get("beginTs"), stats.get("endTs")
    started_at = context.get("captured_at")
    if type(started_at) is not int or type(begin) is not int:
        return "missing_battle_start_time"
    if (type(end) is not int or begin < started_at - 10 or end < started_at - 10
            or end < begin or begin > started_at + 1800):
        return "battle_start_time_mismatch"
    return None


def settlement_key(uid, decoded: dict) -> str:
    """Stable across ciphertext/IV changes; battleId is only a stage locally."""
    stats = (decoded.get("battleData") or {}).get("stats") or {}
    stage = decoded.get("stageId")
    begin, end = stats.get("beginTs"), stats.get("endTs")
    if not isinstance(stage, str) or not stage or type(begin) is not int or type(end) is not int or begin <= 0 or end < begin:
        raise ValueError("battle identity needs stageId and valid beginTs/endTs")
    key = json.dumps([str(uid), stage, begin, end], separators=(",", ":"))
    return hashlib.sha256(key.encode()).hexdigest()


def update_progress(user: dict, decoded: dict, equip_table: dict, context: dict,
                    *, known_char_ids=None):
    """Return (copied_user, report); context is trusted server-side state.

    Required context: uid, stage_id, practice (bool), settlement_success (bool),
    roster_verified=True, owned_char_ids and assist_char_ids (list/set/tuple).
    owned_char_ids must be built from the authenticated account's battle-start
    roster, not copied from an unvalidated request field. Missing evidence skips.
    """
    result = deepcopy(user)
    report = {"changed": {}, "skipped": [], "settlementKey": None,
              "observed": {}}
    if context.get("uid") is None:
        raise ValueError("authenticated uid is required")
    mismatch = battle_start_mismatch(decoded, context)
    if mismatch:
        report["skipped"].append(mismatch)
        return result, report
    report["settlementKey"] = settlement_key(context["uid"], decoded)
    if context.get("settlement_success") is not True:
        report["skipped"].append("settlement_not_confirmed")
        return result, report
    if context.get("practice") is not False:
        report["skipped"].append("practice_or_unknown_mode")
        return result, report
    if decoded.get("completeState") not in (2, 3) or decoded.get("giveUp") != 0 or decoded.get("interrupt") != 0:
        report["skipped"].append("battle_not_successfully_completed")
        return result, report
    stage = decoded.get("stageId")
    owned, assists = context.get("owned_char_ids"), context.get("assist_char_ids")
    if context.get("roster_verified") is not True or not isinstance(owned, (list, set, tuple)) or not isinstance(assists, (list, set, tuple)):
        report["skipped"].append("missing_verified_battle_start_roster")
        return result, report
    own = set(owned) - set(assists)
    current_chars = (user.get("troop") or {}).get("chars") or {}
    own &= {operator.get("charId") for operator in current_chars.values() if isinstance(operator, dict)}
    stats = (decoded.get("battleData") or {}).get("stats") or {}
    casts = {}
    for item in stats.get("skillTrigStats") or []:
        if not isinstance(item, dict) or not isinstance(item.get("Key"), dict):
            continue
        key = (item["Key"].get("charId"), item["Key"].get("skillId"))
        # Identical duplicate keys are not summed: valid client samples contain
        # one aggregated row per pair; duplicates cannot justify extra credit.
        casts[key] = max(casts.get(key, 0), _positive(item.get("Value")))
    deployed = set()
    for item in stats.get("charStats") or []:
        if (isinstance(item, dict) and isinstance(item.get("Key"), dict)
                and (item["Key"].get("counterType") == "SPAWN"
                     or (type(item["Key"].get("counterType")) is int
                         and item["Key"]["counterType"] == 0))
                and _positive(item.get("Value"))):
            deployed.add(item["Key"].get("charId"))
    from .battlelogs import extra_info
    extra = extra_info(stats)
    for key, value in extra.items():
        if isinstance(key, str) and key.startswith("SPAWN,") and _positive(value):
            deployed.add(key.split(",", 1)[1])
    report["observed"] = {
        "stageId": stage,
        "completeState": decoded.get("completeState"),
        "ownedSilverAsh": "char_172_svrash" in own,
        "deployedSilverAsh": "char_172_svrash" in deployed,
        "silverAshS3Casts": casts.get(("char_172_svrash", "skchr_svrash_3"), 0),
        "silverAshTargetKills": _positive(
            extra.get("DEATHDETAIL,char_172_svrash,enemy_1194_krgmtr")),
    }
    missions = equip_table.get("missionList") or {}
    skill_missions = skill_cast_missions(equip_table, known_char_ids)
    for mission_id, definition in missions.items():
        params = definition.get("paramList") or []
        template = definition.get("template")
        amount = target = 0
        if template == "EquipmentSkillCast":
            mission = skill_missions.get(mission_id)
            if mission is None:
                continue
            char_id, skill_id, target = mission
            if char_id not in own:
                if mission_id == "uniequip_002_svrash_1":
                    report["skipped"].append("silverash_skill_requires_owned_operator")
                continue
            amount = casts.get((char_id, skill_id), 0)
            if amount <= 0 and mission_id == "uniequip_002_svrash_1":
                report["skipped"].append("silverash_s3_stat_missing_or_zero")
        elif mission_id == "uniequip_002_svrash_2" and template == "EquipmentEventStageMore" and len(params) == 5:
            required_state, required_stage, char_id, counter, wanted = params
            if stage != required_stage:
                continue
            if decoded.get("completeState") != int(required_state):
                report["skipped"].append("silverash_bi7_requires_three_stars")
                continue
            if char_id not in own:
                report["skipped"].append("silverash_bi7_requires_owned_operator")
                continue
            if char_id not in deployed:
                report["skipped"].append("silverash_bi7_operator_not_deployed")
                continue
            # Only exact per-character/per-enemy DEATHDETAIL matches count.
            # Global kill totals and BOSS/ELITE summaries are not substitutes.
            if counter != "DEATHDETAIL,char_172_svrash,enemy_1194_krgmtr":
                continue
            target = 1
            amount = int(_positive(extra.get(counter)) >= int(wanted))
            if amount <= 0:
                report["skipped"].append("silverash_bi7_exact_enemy_stat_missing_or_zero")
        else:
            continue
        if target <= 0 or amount <= 0:
            continue
        equipment = result.setdefault("equipment", {})
        progress = equipment.setdefault("missions", {})
        previous = progress.get(mission_id, {"value": 0, "target": target})
        if not isinstance(previous, dict) or type(previous.get("value")) is not int or previous["value"] < 0:
            report["skipped"].append("invalid_existing_progress:" + mission_id)
            continue
        updated = dict(previous)
        updated.update(value=max(previous["value"], min(target, previous["value"] + amount)), target=target)
        if updated != previous:
            progress[mission_id] = updated
            report["changed"][mission_id] = updated
    return result, report
