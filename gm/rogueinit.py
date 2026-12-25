"""Typed topic modules for the offline roguelike battle-route mode.

Field shapes are from the public 2.7.81 client dump; identifiers and thresholds
are read from the current Excel. Advanced theme mechanics remain separate from
the common exploration route, rather than inheriting ODPY's cheat presets.
"""


def build_modules(theme, init, table):
    config = table['modules'][theme]
    module = {key: None for key in (
        'san', 'dice', 'totem', 'vision', 'chaos', 'fragment', 'disaster',
        'nodeUpgrade', 'copper', 'wrath', 'sky', 'gridZone', 'scrap', 'weather')}
    if theme == 'rogue_2':
        dice = next(iter(config['dice']['dice']))
        module.update(san={'sanity': 100}, dice={'id': dice, 'count': 1})
    elif theme == 'rogue_3':
        first_range = next(iter(config['chaos']['levelInfoDict'].values()))['0']
        module.update(
            totem={'totemPiece': [], 'predictTotemId': next(iter(config['totemBuff']['totemBuffDatas']))},
            vision={'value': init['initialKey'], 'isMax': False},
            chaos={'value': 0, 'level': 0, 'curMaxValue': first_range['chaosLevelEndNum'],
                   'chaosList': [], 'predict': '', 'lastBattleGain': 0,
                   'deltaChaos': {'dValue': 0, 'preLevel': 0, 'afterLevel': 0, 'dChaos': []}})
    elif theme == 'rogue_4':
        constants = config['fragment']['moduleConsts']
        limit_weight = constants['limitWeightThresholdValue']
        module.update(
            fragment={'totalWeight': 0, 'limitWeight': limit_weight,
                      'overWeight': max(constants['overWeightThresholdValue'], limit_weight * 3 // 2),
                      'fragments': {},
                      'troopWeights': {}, 'troopCarry': [], 'sellCount': 0, 'currInspiration': None},
            disaster={'curDisasterId': None, 'disperseStep': 0},
            nodeUpgrade={'nodeTypeInfoMap': {key: {'tempUpgrade': None, 'upgradeList': []}
                                           for key in config['nodeUpgrade']['nodeUpgradeDataMap']}})
    elif theme == 'rogue_5':
        module.update(copper={'bag': {}, 'redrawCost': 0, 'redrawFreeze': False, 'redrawFreezeCnt': 0},
                      wrath={'wraths': [], 'newWrath': -1}, sky={'zones': {}})
    elif theme == 'rogue_6':
        from .rogue6nodes import empty_weather, weather_phase
        weather_phase(table, mode=init['modeId'], grade=init['modeGrade'])
        module.update(
            gridZone={'zones': {}, 'stepRemain': 16, 'needConfirmStepZero': False},
            scrap={'activeVehicle': {'instId': '', 'isWalk': True}, 'inventory': {}, 'limit': 10},
            weather=empty_weather())
    return module
