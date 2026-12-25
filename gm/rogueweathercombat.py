"""Native battle effects for the remaining Tree Sea ideal domains.

Inputs are pure snapshots; no accounts, clients or assets are modified here.
Native prefab/template evidence and pinned stage-group provenance live under
 tools/_dump/weather-combat-20261026. Group selection is an explicit offline
policy: phase I/II adds native shsdgo2; III also adds shsdgo3. Original server
weather-to-group mapping is unavailable. No spawn routes/counts are invented.
"""
from .rogueweather import covers

SUPPORTED_TYPES = tuple('rogue_6_weather_' + str(n) for n in (1, 2, 3, 4, 6, 10))


def _buff(key, values=(), strings=()):
    return {'key': key, 'blackboard': [
        *({'key': name, 'valueStr': value} for name, value in strings),
        *({'key': name, 'value': value} for name, value in values)]}


def allows_stage(main_id, stage_id):
    """Generation must reject Black-flow ranges containing unsupported fights.

    Other domains use whole-battle native effects and need no stage-specific
    hidden waves. This helper does not decide floor generation probabilities.
    """
    if not isinstance(main_id, str):
        return False
    base, _, phase = main_id.rpartition('_')
    if base not in SUPPORTED_TYPES or phase not in ('a', 'b', 'c'):
        return False
    if base != 'rogue_6_weather_1':
        return True
    return (stage_id in _SHSDGO2_STAGES
            and (phase != 'c' or stage_id in _SHSDGO3_STAGES))


def battle_buffs(current, stage_id=None):
    """Fresh native rune rows, only for this actual covered combat node."""
    if not covers(current, stage_id=stage_id):
        return []
    weather = current['module']['weather']
    main_id = weather.get('currentMain')
    if not isinstance(main_id, str):
        return []
    base, _, phase_name = main_id.rpartition('_')
    if base not in SUPPORTED_TYPES or phase_name not in ('a', 'b', 'c'):
        return []
    phase = ('a', 'b', 'c').index(phase_name)
    if base == 'rogue_6_weather_1':
        if stage_id is None:
            cursor = current['player']['cursor']
            zone = current['map']['zones'][str(cursor['zone'])]
            stage_id = next((node.get('stage') for node in zone['nodes'].values()
                             if node.get('pos') == cursor.get('position')), None)
        # New-domain generation checks the complete covered battle range.
        # A temporary roaming battle may replace the node's native stage:
        # preserve its proven attribute effect without inventing spawn paths
        # or aborting an otherwise valid exploration on a missing group.
        groups = (('shsdgo2', 'shsdgo3') if phase == 2 else ('shsdgo2',))
        if not allows_stage(main_id, stage_id):
            groups = ()
        return [*(_buff('level_hidden_group_enable', strings=[('key', group)])
                  for group in groups),
                _buff('enemy_attribute_mul', [('atk', (.1, .2, .3)[phase]),
                                              ('max_hp', (.1, .2, .3)[phase])])]
    if base == 'rogue_6_weather_2':
        # StormManager itself selects one of four directions with the battle
        # RNG when direction is absent, and refreshes shelter when units move.
        return [_buff('misc_add_env_system', [('atk', (-.2, -.35, -.5)[phase]),
                                             ('level', 1)],
                      [('key', 'env_047_rogue6_storm')]),
                _buff('enemy_attribute_mul', [('move_speed', -.15)])]
    if base == 'rogue_6_weather_3':
        return [_buff('char_ability_new', [('freeze', (5, 10, 15)[phase])],
                      [('key', 'rogue_6_frozen[limited][once]')]),
                _buff('global_buff_normal', [('interval', (60, 45, 30)[phase]),
                                             ('cold_duration', 15)],
                      [('key', 'rogue_6_weather_3')])]
    if base == 'rogue_6_weather_4':
        # DamageScale's physical input template consumes a full multiplier.
        return [_buff('global_buff_normal', [('damage_scale', (1.25, 1.4, 1.7)[phase])],
                      [('key', 'damage_scale[in][phy]')])]
    if base == 'rogue_6_weather_6':
        # Event 35 is ON_OWNER_POST_BORN, not periodic ON_BUFF_TRIGGER.
        # Native template records current HP, damages once, and excludes
        # MOVE_LIKE_RESPAWN_SELF (the portal reposition mechanic).
        return [_buff('global_buff_normal', [('hp_ratio', (.3, .5, .7)[phase])],
                      [('key', 'rogue_6_char_loss_hp')])]
    # PRTS clarifies "image no longer visible" means black silhouettes. The
    # native reusable prefab locks BLACK and preserves targeting and damage.
    # "balck" is the shipped asset's spelling. It also has common_disturb FX.
    return [_buff('char_ability_new', strings=[('key', 'rogue_3_setspinecolorbalck')])]

# Kengxxiao/ArknightsGameData fe7d8d05edc36cf5678a24bfe9e84e891f6cf7ad.
# Only groups proven to spawn native enemy_2137_shsdgo on these exact stages.
_SHSDGO2_STAGES = frozenset((
    'ro6_e_1_1',
    'ro6_e_1_2',
    'ro6_e_1_3',
    'ro6_e_2_1',
    'ro6_e_2_2',
    'ro6_e_2_3',
    'ro6_e_2_4',
    'ro6_e_2_5',
    'ro6_e_2_6',
    'ro6_e_3_1',
    'ro6_e_3_1_dlc1',
    'ro6_e_3_2',
    'ro6_e_3_2_dlc1',
    'ro6_e_3_3',
    'ro6_e_3_3_dlc1',
    'ro6_e_3_4',
    'ro6_e_3_4_dlc1',
    'ro6_e_3_5',
    'ro6_e_3_5_dlc1',
    'ro6_e_3_6',
    'ro6_e_3_6_dlc1',
    'ro6_e_3_7',
    'ro6_e_3_7_dlc1',
    'ro6_e_4_1',
    'ro6_e_4_1_dlc1',
    'ro6_e_4_2',
    'ro6_e_4_2_dlc1',
    'ro6_e_4_3',
    'ro6_e_4_3_dlc1',
    'ro6_e_4_4',
    'ro6_e_4_4_dlc1',
    'ro6_e_4_5',
    'ro6_e_4_5_dlc1',
    'ro6_e_4_6',
    'ro6_e_4_6_dlc1',
    'ro6_e_4_7',
    'ro6_e_4_7_dlc1',
    'ro6_e_4_8',
    'ro6_e_4_8_dlc1',
    'ro6_e_4_9',
    'ro6_e_4_9_dlc1',
    'ro6_e_5_1',
    'ro6_e_5_1_dlc1',
    'ro6_e_5_2',
    'ro6_e_5_2_dlc1',
    'ro6_e_5_3',
    'ro6_e_5_3_dlc1',
    'ro6_e_5_4',
    'ro6_e_5_4_dlc1',
    'ro6_e_5_5',
    'ro6_e_5_5_dlc1',
    'ro6_e_5_6',
    'ro6_e_5_6_dlc1',
    'ro6_e_5_7',
    'ro6_e_5_7_dlc1',
    'ro6_e_5_8',
    'ro6_e_5_8_dlc1',
    'ro6_e_5_9',
    'ro6_e_5_9_dlc1',
    'ro6_e_6_1',
    'ro6_e_6_2',
    'ro6_e_7_1',
    'ro6_e_7_2',
    'ro6_n_1_1',
    'ro6_n_1_2',
    'ro6_n_1_3',
    'ro6_n_2_1',
    'ro6_n_2_2',
    'ro6_n_2_3',
    'ro6_n_2_4',
    'ro6_n_2_5',
    'ro6_n_2_6',
    'ro6_n_3_1',
    'ro6_n_3_1_dlc1',
    'ro6_n_3_2',
    'ro6_n_3_2_dlc1',
    'ro6_n_3_3',
    'ro6_n_3_3_dlc1',
    'ro6_n_3_4',
    'ro6_n_3_4_dlc1',
    'ro6_n_3_5',
    'ro6_n_3_5_dlc1',
    'ro6_n_3_6',
    'ro6_n_3_6_dlc1',
    'ro6_n_3_7',
    'ro6_n_3_7_dlc1',
    'ro6_n_4_1',
    'ro6_n_4_1_dlc1',
    'ro6_n_4_2',
    'ro6_n_4_2_dlc1',
    'ro6_n_4_3',
    'ro6_n_4_3_dlc1',
    'ro6_n_4_4',
    'ro6_n_4_4_dlc1',
    'ro6_n_4_5',
    'ro6_n_4_5_dlc1',
    'ro6_n_4_6',
    'ro6_n_4_6_dlc1',
    'ro6_n_4_7',
    'ro6_n_4_7_dlc1',
    'ro6_n_4_8',
    'ro6_n_4_8_dlc1',
    'ro6_n_4_9',
    'ro6_n_4_9_dlc1',
    'ro6_n_5_1',
    'ro6_n_5_1_dlc1',
    'ro6_n_5_2',
    'ro6_n_5_2_dlc1',
    'ro6_n_5_3',
    'ro6_n_5_3_dlc1',
    'ro6_n_5_4',
    'ro6_n_5_4_dlc1',
    'ro6_n_5_5',
    'ro6_n_5_5_dlc1',
    'ro6_n_5_6',
    'ro6_n_5_6_dlc1',
    'ro6_n_5_7',
    'ro6_n_5_7_dlc1',
    'ro6_n_5_8',
    'ro6_n_5_8_dlc1',
    'ro6_n_5_9',
    'ro6_n_5_9_dlc1',
    'ro6_n_6_1',
    'ro6_n_6_2',
    'ro6_n_7_1',
    'ro6_n_7_2',
))

_SHSDGO3_STAGES = frozenset((
    'ro6_e_1_1',
    'ro6_e_1_2',
    'ro6_e_1_3',
    'ro6_e_2_1',
    'ro6_e_2_2',
    'ro6_e_2_3',
    'ro6_e_2_4',
    'ro6_e_2_5',
    'ro6_e_3_1',
    'ro6_e_3_1_dlc1',
    'ro6_e_3_2',
    'ro6_e_3_2_dlc1',
    'ro6_e_3_3',
    'ro6_e_3_3_dlc1',
    'ro6_e_3_4',
    'ro6_e_3_4_dlc1',
    'ro6_e_3_5',
    'ro6_e_3_5_dlc1',
    'ro6_e_3_6',
    'ro6_e_3_6_dlc1',
    'ro6_e_4_1',
    'ro6_e_4_1_dlc1',
    'ro6_e_4_2',
    'ro6_e_4_2_dlc1',
    'ro6_e_4_3',
    'ro6_e_4_3_dlc1',
    'ro6_e_4_4',
    'ro6_e_4_4_dlc1',
    'ro6_e_4_5',
    'ro6_e_4_5_dlc1',
    'ro6_e_4_6',
    'ro6_e_4_6_dlc1',
    'ro6_e_4_7',
    'ro6_e_4_7_dlc1',
    'ro6_e_5_1',
    'ro6_e_5_1_dlc1',
    'ro6_e_5_2',
    'ro6_e_5_2_dlc1',
    'ro6_e_5_3',
    'ro6_e_5_3_dlc1',
    'ro6_e_5_4',
    'ro6_e_5_4_dlc1',
    'ro6_e_5_5',
    'ro6_e_5_5_dlc1',
    'ro6_e_5_6',
    'ro6_e_5_6_dlc1',
    'ro6_e_5_7',
    'ro6_e_5_7_dlc1',
    'ro6_e_5_8',
    'ro6_e_5_8_dlc1',
    'ro6_e_6_1',
    'ro6_e_6_2',
    'ro6_n_1_1',
    'ro6_n_1_2',
    'ro6_n_1_3',
    'ro6_n_2_1',
    'ro6_n_2_2',
    'ro6_n_2_3',
    'ro6_n_2_4',
    'ro6_n_2_5',
    'ro6_n_3_1',
    'ro6_n_3_1_dlc1',
    'ro6_n_3_2',
    'ro6_n_3_2_dlc1',
    'ro6_n_3_3',
    'ro6_n_3_3_dlc1',
    'ro6_n_3_4',
    'ro6_n_3_4_dlc1',
    'ro6_n_3_5',
    'ro6_n_3_5_dlc1',
    'ro6_n_3_6',
    'ro6_n_3_6_dlc1',
    'ro6_n_4_1',
    'ro6_n_4_1_dlc1',
    'ro6_n_4_2',
    'ro6_n_4_2_dlc1',
    'ro6_n_4_3',
    'ro6_n_4_3_dlc1',
    'ro6_n_4_4',
    'ro6_n_4_4_dlc1',
    'ro6_n_4_5',
    'ro6_n_4_5_dlc1',
    'ro6_n_4_6',
    'ro6_n_4_6_dlc1',
    'ro6_n_4_7',
    'ro6_n_4_7_dlc1',
    'ro6_n_5_1',
    'ro6_n_5_1_dlc1',
    'ro6_n_5_2',
    'ro6_n_5_2_dlc1',
    'ro6_n_5_3',
    'ro6_n_5_3_dlc1',
    'ro6_n_5_4',
    'ro6_n_5_4_dlc1',
    'ro6_n_5_5',
    'ro6_n_5_5_dlc1',
    'ro6_n_5_6',
    'ro6_n_5_6_dlc1',
    'ro6_n_5_7',
    'ro6_n_5_7_dlc1',
    'ro6_n_5_8',
    'ro6_n_5_8_dlc1',
    'ro6_n_6_1',
    'ro6_n_6_2',
))
