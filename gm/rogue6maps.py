"""Validated black-current map templates captured from Lubiao Map Archive.

The archive contributes only observed floor topology and template frequency.
It does not define node-type weights or server behavior. Templates are cached
after first use and sampled by their observed count for the matching floor.
"""
from copy import deepcopy
import json
import os


_CACHE = None
_KNOWN_TERMINALS = {'danger-end', 'danger-enemy'}
_KNOWN_FIXED_NODES = {'rogue-trader'}


def _slot(value, name):
    if (not isinstance(value, list) or len(value) != 2
            or any(type(component) is not int or component < 0 for component in value)):
        raise ValueError(f'路标地图模板的{name}坐标无效')
    return tuple(value)


def _validate_shape(shape, floor):
    if not isinstance(shape, dict):
        raise ValueError('路标地图模板缺少形状对象')
    grid = shape.get('gridShape')
    if (not isinstance(grid, list) or len(grid) != 2
            or any(type(size) is not int or size <= 0 or size >= 100 for size in grid)):
        raise ValueError('路标地图模板网格尺寸无效')
    if type(shape.get('layerIndex')) is not int or shape['layerIndex'] != floor - 1:
        raise ValueError('路标地图模板楼层与目录不一致')
    occupied_list = [_slot(slot, '占位') for slot in shape.get('occupiedSlots', [])]
    occupied = set(occupied_list)
    if not occupied or len(occupied) != len(occupied_list):
        raise ValueError('路标地图模板占位为空或重复')
    width, height = grid
    if any(x >= width or y >= height for x, y in occupied):
        raise ValueError('路标地图模板占位超出网格')
    start = _slot(shape.get('startSlot'), '入口')
    terminals = [_slot(slot, '终点') for slot in shape.get('terminalSlots', [])]
    if start not in occupied or not terminals or len(set(terminals)) != len(terminals):
        raise ValueError('路标地图模板入口或终点无效')
    if any(slot not in occupied for slot in terminals):
        raise ValueError('路标地图模板终点不在占位内')
    if shape.get('terminalType') not in _KNOWN_TERMINALS:
        raise ValueError('路标地图模板终点类型尚未支持')

    adjacency = {slot: set() for slot in occupied}
    edge_pairs = set()
    for edge in shape.get('edges', []):
        if not isinstance(edge, list) or len(edge) != 2:
            raise ValueError('路标地图模板连线格式无效')
        left, right = (_slot(edge[0], '连线'), _slot(edge[1], '连线'))
        if left not in occupied or right not in occupied or left == right:
            raise ValueError('路标地图模板连线端点无效')
        pair = tuple(sorted((left, right)))
        if pair in edge_pairs:
            raise ValueError('路标地图模板连线重复')
        edge_pairs.add(pair)
        adjacency[left].add(right)
        adjacency[right].add(left)
    reached, todo = {start}, [start]
    while todo:
        for target in adjacency[todo.pop()]:
            if target not in reached:
                reached.add(target)
                todo.append(target)
    if reached != occupied:
        raise ValueError('路标地图模板包含从入口不可达的节点')

    fixed = {}
    for entry in shape.get('fixedNodes', []):
        if not isinstance(entry, dict) or entry.get('type') not in _KNOWN_FIXED_NODES:
            raise ValueError('路标地图模板固定节点类型尚未支持')
        slot = _slot(entry.get('slot'), '固定节点')
        if slot not in occupied or slot == start or slot in terminals or slot in fixed:
            raise ValueError('路标地图模板固定节点位置冲突')
        fixed[slot] = entry['type']
    return occupied, adjacency, start, terminals, fixed


def _catalogue():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'rogue6_map_templates.json')
    try:
        with open(path, encoding='utf-8') as stream:
            data = json.load(stream)
    except (OSError, ValueError) as exc:
        raise ValueError('路标地图模板数据缺失或无法读取') from exc
    if (data.get('schemaVersion') != 1 or data.get('topicId') != 'rogue_6'
            or not isinstance(data.get('floors'), list)):
        raise ValueError('路标地图模板目录版本不受支持')
    floors = {}
    seen = set()
    for floor_data in data['floors']:
        floor = floor_data.get('id')
        templates = floor_data.get('templates')
        if (type(floor) is not int or floor not in range(1, 6) or floor in floors
                or not isinstance(templates, list) or not templates):
            raise ValueError('路标地图模板楼层目录无效')
        total = 0
        for item in templates:
            template_id, count, shape = item.get('templateId'), item.get('count'), item.get('shape')
            if (not isinstance(template_id, str) or template_id in seen
                    or type(count) is not int or count <= 0):
                raise ValueError('路标地图模板编号或样本数无效')
            _validate_shape(shape, floor)
            seen.add(template_id)
            total += count
        if type(floor_data.get('sampleCount')) is not int or total != floor_data['sampleCount']:
            raise ValueError('路标地图模板观测频数总和不一致')
        floors[floor] = templates
    if set(floors) != set(range(1, 6)) or len(seen) != 43:
        raise ValueError('路标地图模板目录不完整')
    _CACHE = floors
    return _CACHE


def choose(floor, rng):
    """Choose one observed topology using its archive sample frequency."""
    templates = _catalogue().get(floor)
    if templates is None:
        raise ValueError('该楼层没有路标档案馆地图模板')
    selected = rng.choices(templates, weights=[item['count'] for item in templates], k=1)[0]
    return selected['templateId'], deepcopy(selected['shape'])


def all_templates():
    """Return isolated copies for deterministic topology verification."""
    return {floor: deepcopy(templates) for floor, templates in _catalogue().items()}
