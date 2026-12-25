"""Tree-sea pursuit lifecycle and AP, without persistence or live requests.

The original wire representation of an outside-node battle is unpublished.
This adapter temporarily exposes the real pursuit stage through the native
current node, restoring that node before advancing. It never marks the
original encounter cleared or awards its node-specific loot.
"""
from copy import deepcopy

SHOP_TYPES = (8, 4096, 2097152)
# PRTS lists non-boss pursuit stages on layers I, II, and IV. Layer III has
# three special boss pursuits; layer V has only the Painful Respite pursuit.
NORMAL_POOLS = {1: ('ro6_c_1', 'ro6_c_1_b', 'ro6_c_1_c'),
                2: ('ro6_c_2', 'ro6_c_3', 'ro6_c_4'),
                4: ('ro6_c_5', 'ro6_c_6', 'ro6_c_7')}
# PRTS's pursuit list names these actual special encounters. In particular,
# ro6_b_5_b exists in the topic table but is not listed as a pursuit stage.
BOSS_PURSUIT_VARIANTS = {
    'ro6_b_1': 'ro6_b_1_b',  # Iron Arm -> Mourning Iron Arm
    'ro6_b_2': 'ro6_b_2_b',  # Glorious Expedition -> Golden Calamity
    'ro6_b_3': 'ro6_b_3_b',  # Fanatical Devotion -> Cold Death
    'ro6_b_4': 'ro6_b_4_b',  # Eternal Rest -> Painful Respite
}
FINAL7_RELIC = 'rogue_6_relic_final_7'
MEDAL = 'rogue_6_relic_fight_30'


def require_capacity(current):
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    scrap = (current.get('module') or {}).get('scrap') or {}
    inventory = scrap.get('inventory') or {}
    limit = scrap.get('limit')
    if type(limit) is int and len(inventory) > limit:
        raise ValueError('零件箱已超载，请先出售或丢弃零件再行动')


def initial_steps(private, zone):
    """PRTS floor I..V = 5/6/7/8/8; wings only adds one in floor I."""
    value = min(8, zone + 4)
    if zone == 1 and 'rogue_6_outbuff_37' in private.get('outerUnlocked', []):
        value += 1
    value -= private.pop('pursuitNextPenalty', 0)
    return max(0, value)


def _has_relic(current, relic_id):
    return any(entry.get('id') == relic_id
               for entry in (current.get('inventory', {}).get('relic') or {}).values()
               if isinstance(entry, dict))


def _stage_replacements(detail, relic_id):
    """Read explicit change_stage pairs from the topic's relic data."""
    result = {}
    for buff in ((detail.get('relics') or {}).get(relic_id) or {}).get('buffs', []):
        if buff.get('key') != 'change_stage':
            continue
        board = {row.get('key'): row.get('valueStr')
                 for row in buff.get('blackboard', []) if isinstance(row, dict)}
        source, target = board.get('from'), board.get('to')
        if isinstance(source, str) and source and isinstance(target, str) and target:
            result[source] = target
    return result


def normal_boss_stages(current, detail, zone, bosses):
    """Apply final_7's native stage replacements to the normal III-layer map.

    This is intentionally limited to Tree Sea's regular layer-III bosses.
    Other themes use their change_stage buffs to select different endings; the
    offline engine does not yet carry those ending branches through settlement.
    """
    if ((current.get('game') or {}).get('theme') != 'rogue_6' or zone != 3
            or not _has_relic(current, FINAL7_RELIC)):
        return list(bosses)
    replacements = _stage_replacements(detail, FINAL7_RELIC)
    stages = detail.get('stages') or {}
    for source, target in replacements.items():
        if (not source.startswith('ro6_b_') or not target.startswith('ro6_b_')
                or source not in stages or target not in stages):
            raise ValueError('谒日之祈包含无效的同主题险路关卡替换')
    return [replacements.get(stage, stage) for stage in bosses]


def _stage(current, detail, private, rng):
    cursor = current['player']['cursor']
    zone = cursor['zone']
    if zone in NORMAL_POOLS:
        stages = [s for s in NORMAL_POOLS[zone] if s in detail['stages']]
        if not stages:
            raise ValueError('该区域缺少真实追猎关卡，未生成替代普通战')
        return rng.choice(stages), False
    nodes = current['map']['zones'][str(zone)]['nodes']
    bosses = [n['stage'] for _, n in sorted(nodes.items())
              if n.get('type') == 4 and n.get('stage') in detail['stages']]
    if not bosses:
        raise ValueError('该区域缺少险路恶敌，不能猜测追猎分支')
    boss = bosses[0]

    # final_7 changes only the six stages named by its actual topic-table
    # change_stage buffs. The current route map may already contain that target.
    replacements = _stage_replacements(detail, FINAL7_RELIC)
    reverse = {target: source for source, target in replacements.items()}
    source_boss = reverse.get(boss, boss)
    stage = BOSS_PURSUIT_VARIANTS.get(source_boss, source_boss)
    if stage not in detail['stages']:
        stage = source_boss
    if _has_relic(current, FINAL7_RELIC) or boss in reverse:
        stage = replacements.get(stage, stage)
    if stage not in detail['stages']:
        raise ValueError('主题表缺少对应的追猎关卡，未猜测替代关卡')
    return stage, True


def prepare(current, detail, private, rng):
    player = current['player']
    if ((current.get('game') or {}).get('theme') != 'rogue_6'
            or player.get('state') != 'WAIT_MOVE' or player.get('pending')
            or private.get('routeComplete') or private.get('pursuit')):
        return None
    if not (private.get('portal') or player['cursor'].get('zone', 0) < 6):
        # 结局区（第六/七层）没有普通追猎池；该层 type-4 节点是结局 Boss，
        # 在这里准备追猎会让 battleFill 结算必然节点不匹配而卡死整局。
        return None
    grid = current['module']['gridZone']
    if grid['stepRemain'] != 0 or grid.get('needConfirmStepZero'):
        return None
    require_capacity(current)
    stage, boss = _stage(current, detail, private, rng)
    cursor = player['cursor']
    key = str(cursor['position']['x'] * 100 + cursor['position']['y'])
    zone = current['map']['zones'][str(cursor['zone'])]
    native = grid['zones'][zone['id']]['nodes'][key]
    node = zone['nodes'][key]
    layered_relic_keys = []
    plant_sap_keys = []
    for relic_key, owned in (current.get('inventory', {}).get('relic') or {}).items():
        if not isinstance(owned, dict):
            continue
        if owned.get('id') == 'rogue_6_relic_artifact_3' and not owned.get('used'):
            plant_sap_keys.append(relic_key)
        definition = (detail.get('relics') or {}).get(owned.get('id'), {})
        if any(isinstance(buff, dict) and buff.get('key') == 'layer_zone_end_battle'
               for buff in definition.get('buffs', [])):
            layered_relic_keys.append(relic_key)
    private['pursuit'] = {'zone': cursor['zone'], 'node': key,
                          'originalNode': deepcopy(node), 'originalGrid': deepcopy(native),
                          'stageId': stage, 'boss': boss,
                          'layeredRelicKeys': layered_relic_keys,
                          'plantSapKeys': plant_sap_keys}
    node['type'], node['stage'] = (4 if boss else 1), stage
    native['content']['savage'] = None
    native['content']['shop'] = None
    return key, node


def restore(current, private):
    context = private.pop('pursuit', None)
    if context is None:
        return None
    zone = current['map']['zones'][str(context['zone'])]
    zone['nodes'][context['node']] = context['originalNode']
    current['module']['gridZone']['zones'][zone['id']]['nodes'][context['node']] = context['originalGrid']
    private.pop('preparedNode', None)
    private.pop('preparedStageId', None)
    private.pop('preparedRoamingResident', None)
    return context


def record_victory(current, detail, private, now, pursuit_context=None):
    """Advance held pursuit layers, add the first medal, then charge next-floor AP."""
    from .rogueengine import add_relic
    inventory = current['inventory']['relic']
    captured = set((pursuit_context or {}).get('layeredRelicKeys') or [])
    medal_key = next((key for key, relic in inventory.items()
                      if isinstance(relic, dict) and relic.get('id') == MEDAL), None)
    medal = inventory.get(medal_key) if medal_key is not None else None
    if medal is None:
        add_relic(current, detail, MEDAL, now)
    context = pursuit_context or {}
    for relic_key in context.get('plantSapKeys') or []:
        relic = inventory.get(relic_key)
        if not isinstance(relic, dict) or relic.get('used') or relic.get('id') != 'rogue_6_relic_artifact_3':
            continue
        buffs = (detail.get('relics', {}).get(relic['id']) or {}).get('buffs') or []
        stage_buffs = [b for b in buffs if b.get('key') == 'layer_pass_stage']
        reward_buffs = [b for b in buffs if b.get('key') == 'relic_layer_reward']
        if len(stage_buffs) != 1 or len(reward_buffs) != 1:
            raise ValueError('植浆追猎奖励定义无效')
        from .roguegifts import board
        stages, reward = board(stage_buffs[0]), board(reward_buffs[0])
        if (not isinstance(stages.get('stage_ids'), str) or stages.get('max') != 1
                or reward.get('trig') != 'AFTER_BATTLE' or reward.get('target') != 1
                or reward.get('id') != 'rogue_6_relic_artifact_4'
                or reward.get('count') != 1 or reward.get('limit') != 1):
            raise ValueError('植浆追猎奖励定义不匹配')
        layer = relic.get('layer', 0)
        if type(layer) is not int or not 0 <= layer <= 1:
            raise ValueError('植浆叠层数据无效')
        if layer == 0 and context.get('stageId') in stages['stage_ids'].split(','):
            relic['layer'] = 1
            from .roguerewards import unlocked_relic_ids
            add_relic(current, detail, 'rogue_6_relic_artifact_4', now,
                      unlocked_ids=unlocked_relic_ids(private))
    for relic_key in captured:
        relic = inventory.get(relic_key)
        if not isinstance(relic, dict):
            continue
        definition = (detail.get('relics') or {}).get(relic.get('id'), {})
        layer_buff = next((buff for buff in definition.get('buffs', [])
                           if isinstance(buff, dict)
                           and buff.get('key') == 'layer_zone_end_battle'), None)
        if layer_buff is None:
            continue
        fields = {row.get('key'): row for row in layer_buff.get('blackboard', [])
                  if isinstance(row, dict)}
        init = fields.get('init', {}).get('value', 0)
        maximum = fields.get('max', {}).get('value', 99)
        if not (type(maximum) in (int, float) and float(maximum).is_integer()):
            maximum = 99
        layer = relic.get('layer', init)
        if type(layer) not in (int, float) or not float(layer).is_integer():
            layer = init
        relic['layer'] = min(max(0, int(maximum)), max(0, int(layer)) + 1)
    private['pursuitNextPenalty'] = private.get('pursuitNextPenalty', 0) + 1


def normal_rewards(current, detail, rng):
    from .roguerewards import class_ticket_pool
    pool = class_ticket_pool(current, detail)
    if not pool:
        raise ValueError('追猎缺少有效职业招募券奖励')
    return [{'index': '0', 'items': [{'sub': 0, 'id': rng.choice(pool), 'count': 1}],
             'done': False, 'exDrop': False, 'exDropSrc': ''}]
