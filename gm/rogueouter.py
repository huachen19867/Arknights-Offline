"""New-run Tree Sea technology grants, from the unlocked fixed-table nodes.

Only initialization fields live here; client-owned combat technology is not
copied into unKeepBuff. Existing runs never receive a retroactive grant.
"""


def initialize(current, private, table, *, now):
    theme = current['game']['theme']
    if theme == 'rogue_1':
        if current['game']['mode'] != 'NORMAL':
            return
        prop = current['player']['property']
        buff_block = current.setdefault('buff', {'tmpHP': 0, 'capsule': None, 'squadBuff': []})
        fields = {'display_gold': (prop, 'gold'), 'display_hp': (prop['hp'], 'current'),
                  'display_squad_capacity': (prop, 'capacity'),
                  'display_temp_hp': (buff_block, 'tmpHP')}
        definitions = table['customizeData']['rogue_1']['developments']
        for node_id in private.get('outerUnlocked', []):
            for row in definitions.get(node_id, {}).get('buffDisplayInfo', []):
                target = fields.get(row['displayType'])
                if target:
                    container, key = target
                    container[key] += row['displayNum']
        return
    if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        if current['game']['mode'] != 'NORMAL':
            return
        custom = (table.get('customizeData') or {}).get(theme) or {}
        definitions = (custom.get('commonDevelopment') or custom).get('developments') or {}
        prop = current['player']['property']
        buff_block = current.setdefault('buff', {'tmpHP': 0, 'capsule': None, 'squadBuff': []})
        module = current.get('module') or {}
        for node_id in sorted(set(private.get('outerUnlocked') or [])):
            definition = definitions.get(node_id) or {}
            if definition.get('effectType') not in (None, 'BUFF'):
                continue
            for row in definition.get('buffDisplayInfo') or []:
                dtype = row.get('displayType')
                amount = row.get('displayNum')
                if type(amount) not in (int, float) or int(amount) != amount or amount <= 0:
                    continue
                val = int(amount)
                if dtype == 'display_gold':
                    prop['gold'] += val
                elif dtype == 'display_hp':
                    prop['hp']['current'] += val
                    if prop['hp'].get('max', 0) > 0:
                        prop['hp']['max'] += val
                elif dtype == 'display_pro':
                    prop['shield'] += val
                elif dtype == 'display_squad_capacity':
                    prop['capacity'] += val
                elif dtype == 'display_temp_hp':
                    buff_block['tmpHP'] = int(buff_block.get('tmpHP') or 0) + val
                elif dtype == 'display_dice_point' and theme == 'rogue_2' and isinstance(module.get('dice'), dict):
                    module['dice']['count'] = int(module['dice'].get('count') or 0) + val
                elif dtype == 'display_key_point' and theme == 'rogue_2':
                    consumable = current.setdefault('inventory', {}).setdefault('consumable', {})
                    consumable['rogue_2_key'] = int(consumable.get('rogue_2_key') or 0) + val
                elif dtype == 'display_bur' and theme == 'rogue_4' and isinstance(module.get('fragment'), dict):
                    from .roguesarkaz import _apply_carry_delta
                    _apply_carry_delta(module['fragment'], table['modules'][theme], val)
        return
    if theme != 'rogue_6':
        return
    definitions = table['customizeData']['rogue_6']['commonDevelopment']['developments']
    unlocked = set(private.get('outerUnlocked') or [])
    prop = current['player']['property']
    applied = []
    fields = {'display_gold': 'gold', 'display_pro': 'shield',
              'display_squad_capacity': 'capacity'}
    for node_id in sorted(unlocked):
        definition = definitions.get(node_id) or {}
        if definition.get('effectType') != 'BUFF':
            continue
        for row in definition.get('buffDisplayInfo') or []:
            field = fields.get(row.get('displayType'))
            if not field:
                continue
            amount = row.get('displayNum')
            if type(amount) not in (int, float) or int(amount) != amount or amount < 0:
                raise ValueError('黑流树海初始科技数值无效')
            prop[field] += int(amount)
            applied.append({'node': node_id, 'field': field, 'count': int(amount)})
    # These two KEY nodes have no generic buffDisplayInfo. Their exact raw
    # descriptions both award one seed, independently of the selected squad.
    from .rogue6nodes import grant_scrap
    detail, config = table['details']['rogue_6'], table['modules']['rogue_6']
    for node_id in ('rogue_6_outbuff_25', 'rogue_6_outbuff_35'):
        if node_id in unlocked:
            if node_id not in definitions:
                raise ValueError('初始种子科技定义缺失')
            grant_scrap(current, detail, config, 'rogue_6_scrap_G_01', now=now)
            applied.append({'node': node_id, 'id': 'rogue_6_scrap_G_01', 'count': 1})
    private['initialTechnology'] = {'version': 1, 'grants': applied}
