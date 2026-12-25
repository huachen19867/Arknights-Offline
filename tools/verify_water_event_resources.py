"""In-memory water-theme event resource checks; no account or network IO."""
from copy import deepcopy
from pathlib import Path
import random
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gm import mailcore, roguebattle, rogueengine, rogueimmediate

table = mailcore.load_roguelike_topic()
detail = table['details']['rogue_2']
config = table['modules']['rogue_2']


def user_for(scene, choice):
    return {'rlv2': {'current': {
        'game': {'theme': 'rogue_2'},
        'player': {'property': {'gold': 10, 'hp': {'current': 10, 'max': 10},
                   'population': {'max': 10, 'cost': 0}, 'shield': 0, 'capacity': 1},
                   'pending': [{'type': 'SCENE', 'content': {'scene': {
                       'id': scene, 'choices': {choice: True}}}}],
                   'cursor': {'zone': 1, 'position': {'x': 0, 'y': 0}}},
        'module': {'san': {'sanity': 50}, 'dice': {'count': 1}},
        'inventory': {'relic': {}, 'recruit': {}, 'consumable': {}}}}, '_rogueOffline': {}}


def select(user, choice, seed=1):
    with patch.object(roguebattle, '_maybe_pursuit'), patch.object(roguebattle, '_advance'):
        return roguebattle.apply(user, '/rlv2/selectChoice', {'choice': choice}, table,
                                 now=1, rng=random.Random(seed))[0]


for seed, expected, option in ((1, 'scene_ro2_8_1', 'choice_ro2_8_5'),
                               (5, 'scene_ro2_8_4', 'choice_ro2_8_8')):
    original = user_for('scene_ro2_8_2', 'choice_ro2_8_3')
    after = select(original, 'choice_ro2_8_3', seed)
    player = after['rlv2']['current']['player']
    assert player['property']['hp']['current'] == 8
    scene = player['pending'][0]['content']['scene']
    assert scene['id'] == expected and scene['choices'][option]
    select(after, option)


poor = user_for('scene_ro2_exchange_enter', 'choice_ro2_exchange_7')['rlv2']['current']
poor['player']['property'].update(gold=0, hp={'current': 1, 'max': 10}, population={'max': 3, 'cost': 3})
poor['module']['dice']['count'] = poor['module']['san']['sanity'] = 0
for sid, choices in roguebattle._event_scenes('rogue_2').items():
    assert any(roguebattle._scene_content(sid, choices, detail, current=poor)['scene']['choices'].values()), sid
for cid in ('choice_ro2_king_3', 'choice_ro2_trade4_2', 'choice_ro2_san1_1',
            'choice_ro2_bossa1_1', 'choice_ro2_bossa2_1', 'choice_ro2_8_3'):
    assert not roguebattle._scene_content('scene_ro2_8_2', [cid], detail, current=poor)['scene']['choices'][cid]

for first, price, field, key in ((6, 4, 'population', 'max'), (9, 3, 'hp', 'current')):
    user = user_for('scene_ro2_exchange_enter', f'choice_ro2_exchange_{first}')
    for step in (1, 2):
        choice = f'choice_ro2_exchange_{first + 10 * (step - 1)}'
        user = select(user, choice)
        prop = user['rlv2']['current']['player']['property']
        assert prop[field][key] == 10 - step * price
        assert prop['shield'] == step * price

source = user_for('scene_ro2_exchange_enter', 'choice_ro2_exchange_7')
original = deepcopy(source)
result = select(source, 'choice_ro2_exchange_7')
assert source == original
assert result['rlv2']['current']['player']['property']['hp']['current'] == 7
assert result['rlv2']['current']['module']['dice']['count'] == 2

# Real relic definitions grant their key and companion resources once.
for relic_id, amount in [('rogue_2_relic_grace_57', 1),
                         ('rogue_2_relic_grace_59', 3),
                         ('rogue_2_relic_grace_85', 1)]:
    current = user_for('unused', 'unused')['rlv2']['current']
    current['inventory']['consumable']['rogue_2_key'] = 2
    assert rogueimmediate.relic_reason(detail, detail['relics'][relic_id]) is None
    rogueengine.add_relic(current, detail, relic_id, 1, module_config=config,
                          rng=random.Random(1))
    assert current['inventory']['consumable']['rogue_2_key'] == 2 + amount
    if relic_id.endswith('_57'):
        assert current['module']['dice']['count'] == 2
        assert current['player']['property']['shield'] == 1
    if relic_id.endswith('_85'):
        assert current['player']['property']['gold'] == 20

source = user_for('scene_ro2_exchange_enter', 'choice_ro2_exchange_1')
result = select(source, 'choice_ro2_exchange_1')
assert result['rlv2']['current']['player']['property']['hp'] == {'current': 14, 'max': 14}
assert result['rlv2']['current']['player']['property']['gold'] == 0
source = user_for('scene_ro2_trade1_enter', 'choice_ro2_trade1_2')
result = select(source, 'choice_ro2_trade1_2')
assert result['rlv2']['current']['player']['property']['hp'] == {'current': 8, 'max': 14}

# First-theme healing changes current health but cannot exceed its cap.
source = user_for('scene_bottle2_enter', 'choice_bottle2_1')['rlv2']['current']
source['game']['theme'] = 'rogue_1'
source['player']['property']['hp']['current'] = 9
roguebattle._apply_choice(source, table['details']['rogue_1'], 'rogue_1',
                          'choice_bottle2_1', 1, {}, random.Random(1))
assert source['player']['property']['hp'] == {'current': 10, 'max': 10}

for choice, field, expected in [('choice_ro2_exchange_5', 'dice', 3),
                                ('choice_ro2_blood2_2', 'san', 65)]:
    scene = 'scene_ro2_exchange_enter' if 'exchange' in choice else 'scene_ro2_blood2_enter'
    source = user_for(scene, choice)
    result = select(source, choice)
    key = 'count' if field == 'dice' else 'sanity'
    assert result['rlv2']['current']['module'][field][key] == expected

# Key rewards use the native consumable map, preserving other resources.
for scene, choice, gold, keys in [('scene_ro2_exchange_enter', 'choice_ro2_exchange_3', 0, 1),
                                  ('scene_ro2_key_enter', 'choice_ro2_key_2', 4, 2)]:
    source = user_for(scene, choice)
    source['rlv2']['current']['inventory']['consumable']['rogue_2_key'] = 3
    before = deepcopy(source)
    result = select(source, choice)
    assert source == before
    assert result['rlv2']['current']['player']['property']['gold'] == gold
    assert result['rlv2']['current']['inventory']['consumable']['rogue_2_key'] == 3 + keys

source = user_for('scene_ro2_key_enter', 'choice_ro2_key_2')
source['rlv2']['current']['player']['property']['gold'] = 5
before = deepcopy(source)
try:
    select(source, 'choice_ro2_key_2')
    raise AssertionError('insufficient gold unexpectedly succeeded')
except ValueError:
    assert source == before

# A missing relic cost fails before changes reach the input.
for scene, choice in [('scene_ro2_blood2_enter', 'choice_ro2_blood2_1')]:
    source = user_for(scene, choice)
    before = deepcopy(source)
    try:
        select(source, choice)
        raise AssertionError('unsupported event unexpectedly succeeded')
    except ValueError:
        assert source == before

source = user_for('scene_ro2_blood2_enter', 'choice_ro2_blood2_1')
source['rlv2']['current']['inventory']['relic']['42'] = {
    'id': 'rogue_2_relic_grace_76', 'count': 1, 'used': False, 'ts': 1}
before = deepcopy(source)
result = select(source, 'choice_ro2_blood2_1')
assert source == before
assert '42' not in result['rlv2']['current']['inventory']['relic']
assert result['rlv2']['current']['module']['san']['sanity'] == 90

source['rlv2']['current']['module']['san']['sanity'] = 95
source['rlv2']['current']['inventory']['relic']['42']['count'] = 2
result = select(source, 'choice_ro2_blood2_1')
assert result['rlv2']['current']['inventory']['relic']['42']['count'] == 1
assert result['rlv2']['current']['module']['san']['sanity'] == max(
    row['sanMax'] for row in config['sanCheck']['sanRanges'])
source['rlv2']['current']['inventory']['relic']['43'] = deepcopy(
    source['rlv2']['current']['inventory']['relic']['42'])
before = deepcopy(source)
try:
    select(source, 'choice_ro2_blood2_1')
    raise AssertionError('ambiguous relic cost unexpectedly succeeded')
except ValueError:
    assert source == before
print('water event resource checks passed')
