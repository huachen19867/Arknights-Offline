"""Skin catalog and native character-skin route compatibility."""
from __future__ import annotations

import json
import os
import time
from copy import deepcopy

from . import mailcore as mc

PATHS = {"/charBuild/changeCharSkin", "/charBuild/setDefaultSkill"}


def set_default_skill(uid: int, body: dict) -> dict:
    instance_id = body.get('charInstId')
    index = body.get('defaultSkillIndex')
    if type(instance_id) is not int or instance_id <= 0 or type(index) is not int:
        raise ValueError('干员或技能编号无效')
    key = str(instance_id)
    user = mc.get_user_json(uid)
    before = deepcopy(user)
    operator = ((user.get('troop') or {}).get('chars') or {}).get(key)
    if not isinstance(operator, dict):
        raise ValueError('干员不存在')
    templates = operator.get('tmpl')
    template_id = body.get('templateId')
    if isinstance(templates, dict) and templates:
        template_id = template_id or operator.get('currentTmpl') or operator.get('charId')
        scope = templates.get(template_id)
        if not isinstance(scope, dict):
            raise ValueError('该干员形态尚未拥有')
        delta = {'tmpl': {template_id: {'defaultSkillIndex': index}}}
    else:
        if template_id not in (None, '', operator.get('charId')):
            raise ValueError('该干员没有指定形态')
        scope = operator
        delta = {'defaultSkillIndex': index}
    skills = scope.get('skills')
    if (not isinstance(skills, list) or index < 0 or index >= len(skills)
            or not isinstance(skills[index], dict) or skills[index].get('unlock') != 1):
        raise ValueError('该技能不存在或尚未解锁')
    scope['defaultSkillIndex'] = index
    mc._save_module_change(uid, before, user, 'set_default_skill')
    return {'playerDataDelta': {'modified': {'troop': {'chars': {key: delta}}}, 'deleted': {}}}


def _skin_data() -> dict:
    path = os.path.join(mc.EXCEL_DIR, "skin_table.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _skin_table() -> dict:
    return _skin_data().get("charSkins", {})


def _template_owners(skin_table: dict, playable: set[str]) -> dict[str, str]:
    owners = {}
    for skin in skin_table.values():
        char_id = skin.get("charId")
        template_id = skin.get("tmplId")
        if char_id in playable and isinstance(template_id, str) and template_id:
            owners[template_id] = char_id
    return owners


def load_catalog() -> dict[str, dict]:
    """Return purchasable non-default skins belonging to playable operators."""
    skin_table = _skin_table()
    characters = mc.load_characters()
    playable = set(mc.playable_char_ids())
    template_owners = _template_owners(skin_table, playable)
    catalog = {}
    for skin_id, skin in skin_table.items():
        if "@" not in skin_id or skin.get("isBuySkin") is not True:
            continue
        skin_char_id = skin.get("charId")
        char_id = skin_char_id if skin_char_id in playable else template_owners.get(skin_char_id)
        if char_id not in playable or char_id.startswith(("token_", "trap_")):
            continue
        display = skin.get("displaySkin") or {}
        character = characters.get(char_id) or {}
        catalog[skin_id] = {
            "skinId": skin_id,
            "charId": char_id,
            "skinCharId": skin_char_id,
            "charName": character.get("name") or char_id,
            "skinName": display.get("skinName") or skin_id,
            "obtainApproach": display.get("obtainApproach") or "",
            "sortId": int(display.get("sortId") or 0),
            "tmplId": skin.get("tmplId"),
        }
    return catalog


def list_skins(uid: int) -> dict:
    catalog = load_catalog()
    user = mc.get_user_json(uid)
    skin_data = user.get("skin") or {}
    owned = skin_data.get("characterSkins") or {}
    skins = []
    for entry in catalog.values():
        item = dict(entry)
        item["owned"] = item["skinId"] in owned
        skins.append(item)
    skins.sort(key=lambda item: (item["charName"], item["sortId"], item["skinId"]))
    return {"uid": uid, "skins": skins, "total": len(skins),
            "owned": sum(1 for item in skins if item["owned"])}


def unlock_skins(uid: int, requested: list) -> dict:
    if not isinstance(requested, list) or not requested:
        raise ValueError("请选择要解锁的时装")
    if any(not isinstance(skin_id, str) for skin_id in requested):
        raise ValueError("时装编号无效")
    skin_ids = list(dict.fromkeys(requested))
    catalog = load_catalog()
    invalid = [skin_id for skin_id in skin_ids if skin_id not in catalog]
    if invalid:
        raise ValueError("包含不支持解锁的时装编号")

    user = mc.get_user_json(uid)
    before = deepcopy(user)
    skin_data = user.setdefault("skin", {})
    owned = skin_data.setdefault("characterSkins", {})
    timestamps = skin_data.setdefault("skinTs", {})
    newly_owned = []
    now = int(time.time())
    for skin_id in skin_ids:
        if skin_id in owned:
            continue
        owned[skin_id] = 1
        timestamps[skin_id] = now
        newly_owned.append(skin_id)

    backup = mc._save_module_change(uid, before, user, "unlock_skins")
    return {"uid": uid, "unlocked": len(newly_owned),
            "alreadyOwned": len(skin_ids) - len(newly_owned),
            "requested": len(skin_ids), "backup": backup,
            "skinIds": newly_owned[:30]}


def change_character_skin(uid: int, body: dict) -> dict:
    """Apply the native changeCharSkin request with skin ownership checks."""
    instance_id = body.get("charInstId")
    if isinstance(instance_id, bool) or not str(instance_id).isdigit():
        raise ValueError("无效的干员实例")
    key = str(int(instance_id))
    skin_id = body.get("skinId")
    if not isinstance(skin_id, str) or not skin_id:
        raise ValueError("缺少时装编号")

    excel = _skin_data()
    skin_table = excel.get("charSkins", {})
    skin = skin_table.get(skin_id)
    if not isinstance(skin, dict):
        raise ValueError("时装不存在")
    user = mc.get_user_json(uid)
    before = deepcopy(user)
    chars = (user.get("troop") or {}).get("chars") or {}
    operator = chars.get(key)
    if not isinstance(operator, dict):
        raise ValueError("干员不存在")
    char_id = operator.get("charId")
    skin_char_id = skin.get("charId")
    template_id = skin.get("tmplId")
    if skin_char_id != char_id:
        raise ValueError("该时装不属于此干员")

    if "@" in skin_id:
        if skin_id not in (((user.get("skin") or {}).get("characterSkins")) or {}):
            raise ValueError("尚未拥有该时装")
        if skin.get("isBuySkin") is not True or skin_id not in load_catalog():
            raise ValueError("该时装不可穿戴")

    templates = operator.get("tmpl")
    template = templates.get(template_id) if template_id and isinstance(templates, dict) else None
    if template_id and isinstance(template, dict):
        target_template = template
        changed_char = {"tmpl": {template_id: {"skinId": skin_id}}}
    elif template_id and (not isinstance(templates, dict) or not templates) and template_id == char_id:
        # Some local-service accounts have no materialized Amiya template map.
        # Only the primary form can safely use the legacy top-level field.
        target_template = None
        changed_char = {"skin": skin_id}
    else:
        if template_id:
            raise ValueError("该干员形态尚未拥有")
        target_template = None
        changed_char = {"skin": skin_id}

    if "@" not in skin_id:
        evolve_map = excel.get("buildinEvolveMap") or {}
        scope_id = template_id or char_id
        available = evolve_map.get(scope_id)
        if isinstance(available, dict):
            phases = [int(phase) for phase, available_skin in available.items()
                      if available_skin == skin_id and str(phase).isdigit()]
            if not phases:
                raise ValueError("该默认时装不属于当前形态")
            if int(operator.get("evolvePhase") or 0) < min(phases):
                raise ValueError("当前精英化阶段尚未解锁该默认时装")
        elif not (template_id and isinstance(target_template, dict)):
            raise ValueError("默认时装未在当前形态中定义")

    if isinstance(target_template, dict):
        target_template["skinId"] = skin_id
    else:
        operator["skin"] = skin_id

    mc._save_module_change(uid, before, user, "change_skin")
    return {
        "playerDataDelta": {
            "modified": {"troop": {"chars": {key: changed_char}}},
            "deleted": {},
        }
    }


def handle(path: str, body: dict, uid: int) -> dict | None:
    if path not in PATHS:
        return None
    if path == '/charBuild/setDefaultSkill':
        return set_default_skill(uid, body)
    return change_character_skin(uid, body)
