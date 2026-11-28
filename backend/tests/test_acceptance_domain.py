"""盲样配对验收的领域用例：配对、逐档闸门、两套与配不齐。"""

from src.domain.fixtures import demo_rows, pairing_rows
from src.domain.fitting import Histogram, QuantileMap
from src.domain.pairing import (
    PairReading,
    build_sets,
    grade_stats,
    parse_pairing_rows,
    plan_group,
    analyze,
    analyze_set,
)
from src.domain.records import assemble, parse_rows
from src.domain.spec import PAIRING_COLUMNS

FINE, MEDIUM, COARSE = 150.0, 212.0, None


def mapping():
    study = assemble(parse_rows(demo_rows()))
    return QuantileMap(Histogram.fit(study.baseline['test']), Histogram.fit(study.baseline['reference']))


def _reading(bench, group, bag, rid, d50, source='original'):
    return PairReading('blind', bench, group, bag, rid, d50, source)


def test_parse_rejects_late_without_bag():
    rows = pairing_rows()
    rows[16]['source'] = 'late'  # 盲样待校准台读数，袋标置空 -> 晚到须带袋标
    rows[16]['bag'] = ''
    try:
        parse_pairing_rows(rows, PAIRING_COLUMNS)
    except ValueError as error:
        assert '晚到记录须带袋标' in str(error)
    else:
        raise AssertionError('晚到无袋标理应被拒')


def test_parse_rejects_duplicate_reading_id():
    rows = pairing_rows()
    rows[17]['reading_id'] = rows[16]['reading_id']
    try:
        parse_pairing_rows(rows, PAIRING_COLUMNS)
    except ValueError as error:
        assert 'reading_id 重复' in str(error)
    else:
        raise AssertionError('重复 reading_id 理应被拒')


def test_plan_group_fixes_bags_and_leaves_pool():
    readings = [
        _reading('test', 'G', 'B1', 't1', 120),
        _reading('reference', 'G', 'B1', 'r1', 130),
        _reading('test', 'G', '', 't2', 160),
        _reading('reference', 'G', '', 'r2', 180),
        _reading('test', 'G', '', 't3', 200),
    ]
    plan = plan_group(readings)
    assert len(plan.fixed) == 1
    assert {r.reading_id for r in plan.pool_test} == {'t2', 't3'}
    assert {r.reading_id for r in plan.pool_reference} == {'r2'}
    # 2 test vs 1 reference in pool -> not pairable.
    assert plan.pairable is False


def test_bag_conflict_on_same_side_falls_back_to_pool():
    readings = [
        _reading('test', 'G', 'B1', 't1', 120),
        _reading('test', 'G', 'B1', 't1b', 125),
        _reading('reference', 'G', 'B1', 'r1', 130),
    ]
    plan = plan_group(readings)
    assert plan.fixed == ()
    assert len(plan.pool_test) == 2 and len(plan.pool_reference) == 1


def test_worst_case_pairing_is_not_best_case():
    """组内无袋标时，换算必须在最不利配对下仍严格更优，才能过档。"""
    readings = [
        _reading('test', 'G', '', 't1', 141), _reading('reference', 'G', '', 'r1', 157),
        _reading('test', 'G', '', 't2', 205), _reading('reference', 'G', '', 'r2', 224),
    ]
    stats = grade_stats(plan_group(readings), mapping(), 150.0, 212.0)
    # 最不利配对让 max_diff 大于 min_diff，说明确实在全部可行配对里取最坏。
    assert stats['medium']['max_diff'] > stats['medium']['min_diff']
    assert stats['medium']['max_diff'] >= 0


def test_demo_fixture_fine_stops_medium_passes_coarse_two_set_stop():
    study = parse_pairing_rows(pairing_rows(), PAIRING_COLUMNS)
    result = analyze(study, {})
    acceptance = result['acceptance']
    assert acceptance['fine']['status'] == 'stop'
    assert acceptance['medium']['status'] == 'pass'
    # coarse 原登记通过，晚到覆盖后停领：两套交集即停领。
    assert acceptance['coarse']['status'] == 'stop'
    assert acceptance['coarse']['sets'] == {'original': True, 'late': False}
    assert acceptance['medium']['sets'] == {'original': True, 'late': True}


def test_transfer_items_follow_grade_acceptance():
    study = parse_pairing_rows(pairing_rows(), PAIRING_COLUMNS)
    result = analyze(study, {})
    by_sample = {item['sample_id']: item for item in result['items']}
    # 中等档领料，粗档停领。
    assert by_sample['GB-1129-02']['converted_grade'] == 'medium'
    assert by_sample['GB-1129-02']['acceptance'] == 'pass'
    assert by_sample['GB-1129-03']['converted_grade'] == 'coarse'
    assert by_sample['GB-1129-03']['acceptance'] == 'stop'
    # 换不出的读数不挂档。
    assert by_sample['GB-1129-05']['converted_grade'] is None
    assert by_sample['GB-1129-05']['acceptance'] == 'not_gradable'


def test_late_overrides_only_bagged_slots():
    readings = [
        _reading('test', 'G', 'B1', 't1', 224, 'original'),
        _reading('reference', 'G', 'B1', 'r1', 244, 'original'),
        _reading('test', 'G', '', 't2', 150, 'original'),
        _reading('reference', 'G', '', 'r2', 168, 'original'),
        _reading('test', 'G', 'B1', 't1-late', 251, 'late'),
    ]
    sets = build_sets(readings)
    original, late = sets
    assert len(original['readings']) == 4
    # 晚到覆盖 B1 的测试读数，无袋标的 t2 保留。
    late_ids = {r.reading_id for r in late['readings']}
    assert 't1-late' in late_ids and 't1' not in late_ids
    assert 't2' in late_ids


def test_unpairable_set_fails_every_grade():
    readings = [
        _reading('test', 'G', '', 't1', 160), _reading('reference', 'G', '', 'r1', 180),
        _reading('test', 'G', '', 't2', 200),
    ]
    report = analyze_set(readings, mapping(), 150.0, 212.0)
    assert report['grades']['medium']['pairable'] is False
    assert report['grades']['medium']['passed'] is False


def test_no_truth_in_grade_cannot_pass():
    # 只有 fine 真值的盲样，粗档没有真值，不能声称换算更优。
    readings = [
        _reading('test', 'G', 'B1', 't1', 108), _reading('reference', 'G', 'B1', 'r1', 119),
    ]
    report = analyze_set(readings, mapping(), 150.0, 212.0)
    assert report['grades']['coarse']['truth_count'] == 0
    assert report['grades']['coarse']['passed'] is False
