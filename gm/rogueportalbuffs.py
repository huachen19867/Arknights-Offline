"""Client-backed, whole-zone Black-flow Tree Sea utopia battle effects.

The native asset names contain ``wooden_weather``; activation still comes
from map zone.variation, independently of the regional weather module.
See docs/recon/树洞乌托邦战斗效果-20261023.md for the asset/native evidence.
"""

OPERATORS = 'WARRIOR|SNIPER|TANK|MEDIC|SUPPORT|CASTER|SPECIAL|PIONEER'


def _buff(key, values=(), strings=()):
    return {'key': key, 'blackboard': [
        *({'key': name, 'valueStr': value} for name, value in strings),
        *({'key': name, 'value': value} for name, value in values)]}


def battle_buffs(current):
    """Return fresh rune rows for the active portal's exact variation only."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return []
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone = ((current.get('map') or {}).get('zones') or {}).get(str(cursor.get('zone'))) or {}
    if not str(zone.get('id', '')).startswith('zone_portal_'):
        return []
    variants = zone.get('variation', [])
    if not isinstance(variants, list) or len(variants) != 1:
        return []
    variant = variants[0]
    if variant == 'variation_1':
        # The aura marks enemies in x-4; its passive template scales only
        # physical/magical damage to targets without this owner's mark.
        return [_buff('char_attribute_mul', [('atk', 0.5)]),
                _buff('char_ability_new', [('damage_scale', 0.2)],
                      [('key', 'rogue_6_wooden_weather_1'), ('range_id', 'x-4')])]
    if variant == 'variation_2':
        # The existing client template performs retreat/rebuild, random
        # orientation, and the cooldown; the server never fabricates movement.
        return [_buff('char_skill_cost_mul', [('scale', 0.6)],
                      [('selector.profession', OPERATORS)]),
                _buff('global_buff_normal', [('cooldown', 3), ('scale', 1)],
                      [('key', 'rogue_6_wooden_weather_2')])]
    if variant == 'variation_3':
        # Client prefab already ticks every second, excludes hostile
        # character/token/trap units, and suppresses defensive SP recovery.
        return [_buff('global_buff_normal', [('ally_damage', 0.03), ('enemy_damage', 0.005)],
                      [('key', 'rogue_6_wooden_weather_3')])]
    if variant == 'variation_4':
        # Omitting range_id makes Unit.AssignDynamicAbility keep the unit's
        # current attack range. Derived buffs strip their exact buffKey prefix.
        return [_buff('char_ability_new', [
            ('rogue_6_wooden_weather_4[real].attack_speed', 30),
            ('rogue_6_wooden_weather_4[down].attack_speed', -50)],
            [('key', 'rogue_6_wooden_weather_4'), ('selector.profession', OPERATORS)])]
    if variant == 'variation_7':
        # Preserve the existing server-resolved gold effect and 100-gold cap.
        gold = min(100, max(0, current['player']['property']['gold']))
        return [_buff('global_buff_normal', [(field, 1 + coefficient * gold)], [('key', key)])
                for key, field, coefficient in (
                    ('enemy_atk_down', 'atk', 0.004),
                    ('enemy_max_hp_down', 'max_hp', 0.01))]
    return []
