"""Resolve upgraded squad variants before presenting the initial choices.

bandRef supplies identity (normalBandId) and upgrade order (bandLevel).
Each theme's development/difficulty prerequisites and E2 special-operator
conditions come from the current topic table. This only selects offered
variants; it never edits unlocks or an active squad.
"""


def initial_bands(user, theme, init, table):
    bands = list(dict.fromkeys(init['initialBandRelic']))
    detail = table['details'][theme]
    if theme != 'rogue_6':
        # 初始选择会直接结算 immediate_reward：奖励池未接入的 band 一选
        # 就抛错（rogue_4_band_22 / rogue_5_band_23 → pool_remix_band 等）。
        # 按卡池同款纪律先剔除，池接入后再恢复。
        from .roguerewards import unsupported_pool_relics
        blocked = unsupported_pool_relics(detail)
        bands = [band for band in bands if band not in blocked]
    refs = detail.get('bandRef') or {}
    if not refs:
        return bands
    outer = user.get('rlv2', {}).get('outer', {}).get(theme) or {}
    unlocked = (outer.get('buff') or {}).get('unlocked') or {}
    custom = (table.get('customizeData') or {}).get(theme) or {}
    development = custom.get('commonDevelopment') or {}
    grade = init.get('modeGrade', 0)

    def has(node):
        value = unlocked.get(node, 0)
        return type(value) is int and value > 0

    def difficulty(node):
        info = (development.get('developmentsDifficultyNodeInfos') or {}).get(node)
        if not info:
            return False
        fronts = [front for link in info.get('nodeMap') or [] for front in link.get('frontNodes') or []]
        return grade >= info['enableGrade'] and any(has(front) for front in fronts)

    def evolved(char_id):
        for char in (user.get('troop', {}).get('chars') or {}).values():
            if not isinstance(char, dict) or char.get('charId') != char_id:
                continue
            phase = char.get('evolvePhase')
            if phase == 2 or phase == 'PHASE_2':
                return True
        return False

    requirements = {
        # rogue_2 水月：认知塑造节点逐档替换
        'rogue_2_band_12': lambda: has('rogue_2_outbuff_30'),
        'rogue_2_band_13': lambda: has('rogue_2_outbuff_30') and has('rogue_2_outbuff_35'),
        'rogue_2_band_14': lambda: has('rogue_2_outbuff_30') and has('rogue_2_outbuff_35') and has('rogue_2_outbuff_52'),
        'rogue_2_band_16': lambda: has('rogue_2_outbuff_41'),
        'rogue_2_band_17': lambda: has('rogue_2_outbuff_41') and has('rogue_2_outbuff_46'),
        'rogue_2_band_18': lambda: has('rogue_2_outbuff_41') and has('rogue_2_outbuff_46') and has('rogue_2_outbuff_51'),
        'rogue_2_band_20': lambda: has('rogue_2_outbuff_8'),
        'rogue_2_band_21': lambda: has('rogue_2_outbuff_8') and has('rogue_2_outbuff_16'),
        'rogue_2_band_22': lambda: has('rogue_2_outbuff_8') and has('rogue_2_outbuff_16') and has('rogue_2_outbuff_50'),
        # rogue_4 萨卡兹：历史重构难度节点与分队强化节点逐档替换
        'rogue_4_band_2': lambda: difficulty('rogue_4_difficulty_1'),
        'rogue_4_band_5': lambda: difficulty('rogue_4_difficulty_2'),
        'rogue_4_band_7': lambda: difficulty('rogue_4_difficulty_3'),
        'rogue_4_band_15': lambda: has('rogue_4_outbuff_34'),
        'rogue_4_band_24': lambda: has('rogue_4_outbuff_34') and has('rogue_4_outbuff_70'),
        'rogue_4_band_17': lambda: has('rogue_4_outbuff_33'),
        'rogue_4_band_23': lambda: has('rogue_4_outbuff_33') and has('rogue_4_outbuff_68'),
        'rogue_4_band_19': lambda: has('rogue_4_outbuff_35'),
        'rogue_4_band_25': lambda: has('rogue_4_outbuff_35') and has('rogue_4_outbuff_69'),
        'rogue_4_band_26': lambda: has('rogue_4_outbuff_65'),
        'rogue_4_band_27': lambda: has('rogue_4_outbuff_65') and has('rogue_4_outbuff_75'),
        'rogue_4_band_28': lambda: has('rogue_4_outbuff_64'),
        'rogue_4_band_29': lambda: has('rogue_4_outbuff_64') and has('rogue_4_outbuff_74'),
        # rogue_5 界园：电弧精二、古今学识难度节点与分队强化节点逐档替换
        'rogue_5_band_2': lambda: difficulty('rogue_5_difficulty_1'),
        'rogue_5_band_4': lambda: evolved('char_4195_radian'),
        'rogue_5_band_6': lambda: difficulty('rogue_5_difficulty_2'),
        'rogue_5_band_14': lambda: difficulty('rogue_5_difficulty_3'),
        'rogue_5_band_16': lambda: has('rogue_5_outbuff_37'),
        'rogue_5_band_27': lambda: has('rogue_5_outbuff_37') and has('rogue_5_outbuff_62'),
        'rogue_5_band_18': lambda: has('rogue_5_outbuff_39'),
        'rogue_5_band_29': lambda: has('rogue_5_outbuff_39') and has('rogue_5_outbuff_63'),
        'rogue_5_band_20': lambda: has('rogue_5_outbuff_38'),
        'rogue_5_band_28': lambda: has('rogue_5_outbuff_38') and has('rogue_5_outbuff_61'),
        # rogue_6 黑流：既有规则原样保留
        'rogue_6_band_2': lambda: difficulty('rogue_6_difficulty_1'),
        'rogue_6_band_22': lambda: evolved('char_4230_mcnist'),
        'rogue_6_band_5': lambda: difficulty('rogue_6_difficulty_2'),
        'rogue_6_band_7': lambda: difficulty('rogue_6_difficulty_3'),
        'rogue_6_band_16': lambda: has('rogue_6_outbuff_43'),
        'rogue_6_band_18': lambda: has('rogue_6_outbuff_45'),
        'rogue_6_band_20': lambda: has('rogue_6_outbuff_44'),
        'rogue_6_band_25': lambda: has('rogue_6_outbuff_43') and has('rogue_6_outbuff_55'),
        'rogue_6_band_26': lambda: has('rogue_6_outbuff_45') and has('rogue_6_outbuff_57'),
        'rogue_6_band_27': lambda: has('rogue_6_outbuff_44') and has('rogue_6_outbuff_56'),
    }
    groups = {}
    for item_id in bands:
        ref = refs.get(item_id) or {}
        normal = ref.get('normalBandId') or item_id
        group = groups.setdefault(normal, [])
        if ref.get('bandLevel', 0) == 0 or (
                item_id in requirements and requirements[item_id]()):
            group.append(item_id)
    # Keep the table's family order. Do not deduplicate on translated names:
    # those are presentation text, while normalBandId is the actual identity.
    return [max(candidates, key=lambda item: refs.get(item, {}).get('bandLevel', 0))
            for candidates in groups.values() if candidates]
