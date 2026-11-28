"""盲样配对验收：组内一对一配对、按参考档比错档数、逐档领料闸门。

业务口径（与 BUSINESS.md「盲样配对验收与逐档领料」一致）：

* 盲样读数来自两台设备。部分读数带袋标（bag），袋标相同且两侧各一份时即为同一
  袋，配对固定；其余读数只知同组，组内待校准台读数与参考台读数一对一配对，
  必须考虑所有可行配对，而不是按编号顺位配一次。
* 每个配对里，参考读数按参考档界定真值档。待校准台读数有两种预判：原读数直接
  套参考档界，或经分位数换算后再套参考档界。换算落在校准区外或空档（换不出）
  时该预判按错档计。
* 某参考档下，换算的错档数必须**在每个可行配对里都严格少于**原读数的错档数，
  该档才准领料；否则该档停领。
* 晚到的袋标记录与原登记冲突时，原登记与晚到各成一套分别计算；任一套配不齐
  （某组两侧待配数量不等）该套即不过。两套都过的档照常领，有一套不过就停领。
"""

from dataclasses import dataclass

from .decisions import grade
from .fitting import MAPPED, Histogram, QuantileMap
from .records import Bin
from .spec import (
    BASELINE,
    BLIND,
    GRADES,
    LATE,
    MAX_DIAMETER_UM,
    ORIGINAL,
    REFERENCE,
    TEST,
    TRANSFER,
    validate_options,
)

# 单组待配池上限，避免指派与配对枚举规模失控。
MAX_POOL = 240


@dataclass(frozen=True)
class PairReading:
    stage: str
    bench: str
    group: str
    bag: str
    reading_id: str
    d50_um: float
    source: str


@dataclass(frozen=True)
class PairStudy:
    baseline: dict[str, list[Bin]]
    blind: tuple[PairReading, ...]
    transfer: tuple[PairReading, ...]


# ---------------------------------------------------------------------------
# 解析与组装
# ---------------------------------------------------------------------------


def _diameter(value: str, line: int, field: str) -> float:
    try:
        diameter = float(value)
    except ValueError as exc:
        raise ValueError(f'CSV 第 {line} 行的 {field} 必须为粒径数值') from exc
    if not 0 < diameter <= MAX_DIAMETER_UM:
        raise ValueError(f'CSV 第 {line} 行的 {field} 必须大于 0 且不超过 {MAX_DIAMETER_UM:g} μm')
    return diameter


def parse_pairing_rows(raw_rows: list[dict[str, str]], columns: tuple[str, ...]) -> PairStudy:
    """校验配对台账行，组装校准直方图、盲样读数与待分档读数。"""
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError('CSV 至少需要一行记录')
    baseline: dict[str, list[Bin]] = {TEST: [], REFERENCE: []}
    blind: list[PairReading] = []
    transfer: list[PairReading] = []
    ids: set[str] = set()
    fields = set(columns)
    for line, raw in enumerate(raw_rows, start=2):
        if not isinstance(raw, dict) or raw.keys() != fields or any(not isinstance(v, str) for v in raw.values()):
            raise ValueError(f'CSV 第 {line} 行必须使用以下文本字段：{", ".join(columns)}')
        cell = {field: raw[field].strip() for field in columns}
        stage, bench = cell['stage'], cell['bench']
        if stage not in (BASELINE, BLIND, TRANSFER) or bench not in (TEST, REFERENCE):
            raise ValueError(f'CSV 第 {line} 行的 stage 或 bench 无效')

        if stage == BASELINE:
            if (cell['d50_um'] or cell['reading_id'] or cell['bag'] or cell['source']
                    or not cell['group'] or not cell['bead_count'].isascii()
                    or not cell['bead_count'].isdecimal() or len(cell['bead_count']) > 10):
                raise ValueError(f'CSV 第 {line} 行的基线记录须填写 group 与整数 bead_count，其余读数列留空')
            start = _diameter(cell['lower_um'], line, 'lower_um')
            stop = _diameter(cell['upper_um'], line, 'upper_um')
            amount = int(cell['bead_count'])
            if start >= stop or amount > 1_000_000_000:
                raise ValueError(f'CSV 第 {line} 行的筛孔区间须递增且珠粒数不得超过 10 亿')
            baseline[bench].append(Bin(bench, cell['group'], start, stop, amount))
            continue

        reading_id = cell['reading_id']
        if not reading_id or len(reading_id) > 80 or not reading_id.isprintable():
            raise ValueError(f'CSV 第 {line} 行的 reading_id 须为 1 至 80 个可打印字符')
        if reading_id in ids:
            raise ValueError(f'CSV 第 {line} 行的 reading_id 重复：{reading_id}')
        ids.add(reading_id)
        if cell['lower_um'] or cell['upper_um'] or cell['bead_count']:
            raise ValueError(f'CSV 第 {line} 行的读数记录须将三个直方图字段留空')
        bag = cell['bag']
        if len(bag) > 80 or not bag.isprintable():
            raise ValueError(f'CSV 第 {line} 行的袋标须为不超过 80 个可打印字符或留空')
        source = cell['source'] or ORIGINAL
        if source not in (ORIGINAL, LATE):
            raise ValueError(f'CSV 第 {line} 行的 source 须为 original 或 late')
        if source == LATE and not bag:
            raise ValueError(f'CSV 第 {line} 行的晚到记录须带袋标')
        d50 = _diameter(cell['d50_um'], line, 'd50_um')

        if stage == BLIND:
            if not cell['group']:
                raise ValueError(f'CSV 第 {line} 行的盲样须填写 group')
            blind.append(PairReading(BLIND, bench, cell['group'], bag, reading_id, d50, source))
        else:
            if bench != TEST:
                raise ValueError(f'CSV 第 {line} 行的待分档记录只接受待校准台读数')
            if source != ORIGINAL:
                raise ValueError(f'CSV 第 {line} 行的待分档记录不得标记为晚到')
            transfer.append(PairReading(TRANSFER, bench, cell['group'], '', reading_id, d50, ORIGINAL))

    for bench, bins in baseline.items():
        if len({entry.sample_id for entry in bins}) != 1 or sum(entry.bead_count > 0 for entry in bins) < 2:
            raise ValueError(f'{bench} 台须提供一份基线直方图，至少两个区间的计数为正')
        bins.sort(key=lambda entry: entry.lower_um)
        if any(first.upper_um != second.lower_um for first, second in zip(bins, bins[1:])):
            raise ValueError(f'{bench} 台基线区间须首尾相接，空区间请显式填写 0')
    if not blind:
        raise ValueError('至少需要一组盲样读数')
    return PairStudy(baseline,
                     tuple(sorted(blind, key=lambda r: r.reading_id)),
                     tuple(sorted(transfer, key=lambda r: r.reading_id)))


# ---------------------------------------------------------------------------
# 组内配对：袋标固定 + 待配池一对一
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GroupPlan:
    """一个组里已由袋标固定的一对一配对，以及仍待一对一的双侧读数。"""

    group: str
    fixed: tuple[tuple[PairReading, PairReading], ...]
    pool_test: tuple[PairReading, ...]
    pool_reference: tuple[PairReading, ...]

    @property
    def pairable(self) -> bool:
        return len(self.pool_test) == len(self.pool_reference)


def plan_group(readings) -> GroupPlan:
    """按袋标固定可确认的一对一，其余读数进入组内待配池。"""
    readings = sorted(readings, key=lambda r: r.reading_id)
    group = readings[0].group
    tests = [r for r in readings if r.bench == TEST]
    refs = [r for r in readings if r.bench == REFERENCE]
    by_bag_test: dict[str, list[PairReading]] = {}
    by_bag_ref: dict[str, list[PairReading]] = {}
    for reading in tests:
        if reading.bag:
            by_bag_test.setdefault(reading.bag, []).append(reading)
    for reading in refs:
        if reading.bag:
            by_bag_ref.setdefault(reading.bag, []).append(reading)

    fixed: list[tuple[PairReading, PairReading]] = []
    used: set[str] = set()
    for bag in sorted(set(by_bag_test) & set(by_bag_ref)):
        left, right = by_bag_test[bag], by_bag_ref[bag]
        # 同一袋标在同侧出现多份时无法确认固定配对，全部退回待配池。
        if len(left) == 1 and len(right) == 1:
            fixed.append((left[0], right[0]))
            used.update((left[0].reading_id, right[0].reading_id))
    pool_test = [r for r in tests if r.reading_id not in used]
    pool_ref = [r for r in refs if r.reading_id not in used]
    if len(pool_test) > MAX_POOL or len(pool_ref) > MAX_POOL:
        raise ValueError(f'组 {group} 的待配读数超过 {MAX_POOL} 个，请拆分台账后重试')
    return GroupPlan(group, tuple(fixed), tuple(pool_test), tuple(pool_ref))


# ---------------------------------------------------------------------------
# 逐档错档数：求所有可行配对下“换算错档数 − 原读数错档数”的极值
# ---------------------------------------------------------------------------


def _converted_grade(reading: PairReading, mapping: QuantileMap, fine: float, coarse: float):
    converted = mapping.convert(reading.d50_um)
    if converted.status != MAPPED or converted.reference_um is None:
        return None
    return grade(converted.reference_um, fine, coarse)


def _prediction_grade(reading: PairReading, mapping: QuantileMap, fine: float, coarse: float):
    """返回 (原读数档, 换算档或 None)。"""
    return grade(reading.d50_um, fine, coarse), _converted_grade(reading, mapping, fine, coarse)


def _errors_for(predicted, target: str) -> int:
    """待判档为 predicted 时，对真值档 target 是否算一次错档。"""
    return 0 if predicted == target else 1


def _grade_balance(plan: GroupPlan, mapping: QuantileMap, fine: float, coarse: float) -> dict:
    """每个参考档：固定配对的错档数、待配池各测试读数相对本档的净差、以及参考真值分布。"""
    fixed_raw = {g: 0 for g in GRADES}
    fixed_conv = {g: 0 for g in GRADES}
    fixed_truth = {g: 0 for g in GRADES}
    for test, ref in plan.fixed:
        truth = grade(ref.d50_um, fine, coarse)
        fixed_truth[truth] += 1
        raw, conv = _prediction_grade(test, mapping, fine, coarse)
        fixed_raw[truth] += _errors_for(raw, truth)
        fixed_conv[truth] += _errors_for(conv, truth)

    # 待配池：每个测试读数若配给某参考读数，只在参考真值等于目标档时计入本档。
    delta: dict[str, dict[str, int]] = {}
    pool_conv = {}
    pool_raw = {}
    for test in plan.pool_test:
        raw, conv = _prediction_grade(test, mapping, fine, coarse)
        pool_conv[test.reading_id] = conv
        pool_raw[test.reading_id] = raw
        delta[test.reading_id] = {g: _errors_for(conv, g) - _errors_for(raw, g) for g in GRADES}
    truth_by_ref = {ref.reading_id: grade(ref.d50_um, fine, coarse) for ref in plan.pool_reference}
    return {'fixed_raw': fixed_raw, 'fixed_conv': fixed_conv, 'fixed_truth': fixed_truth,
            'delta': delta, 'pool_conv': pool_conv, 'pool_raw': pool_raw,
            'truth_by_ref': truth_by_ref}


def _worst_and_best(balance, target: str) -> dict:
    """在待配池里，把若干测试读数配给真值属于 target 的参考读数时的最大 / 最小净差。

    所有测试读数在池内可互换，故极值等于把 m 个真值为 target 的参考读数配给
    净差最大（或最小）的 m 个测试读数；m 为本档待配参考读数个数。
    """
    delta = balance['delta']
    truth_by_ref = balance['truth_by_ref']
    m = sum(1 for value in truth_by_ref.values() if value == target)
    ordered = sorted(delta, key=lambda rid: (delta[rid][target], rid))
    lowest = ordered[:m]
    highest = ordered[len(ordered) - m:] if m else []
    worst = sum(delta[rid][target] for rid in highest)
    best = sum(delta[rid][target] for rid in lowest)
    return {'count': m, 'worst': worst, 'best': best, 'worst_ids': highest, 'best_ids': lowest}


def grade_stats(plan: GroupPlan, mapping: QuantileMap, fine: float, coarse: float) -> dict:
    """对单个组，逐档给出“最不利配对”下的错档数与判定。"""
    balance = _grade_balance(plan, mapping, fine, coarse)
    stats = {}
    for target in GRADES:
        truth_count = balance['fixed_truth'][target] + sum(
            1 for value in balance['truth_by_ref'].values() if value == target)
        raw_errors = balance['fixed_raw'][target]
        conv_errors = balance['fixed_conv'][target]
        if plan.pairable:
            extreme = _worst_and_best(balance, target)
            # 最不利配对：尽量让换算漏判的测试读数配到真值为本档的参考读数。
            worst_conv = conv_errors + sum(
                _errors_for(balance['pool_conv'][rid], target) for rid in extreme['worst_ids'])
            worst_raw = raw_errors + sum(
                _errors_for(balance['pool_raw'][rid], target) for rid in extreme['worst_ids'])
            best_conv = conv_errors + sum(
                _errors_for(balance['pool_conv'][rid], target) for rid in extreme['best_ids'])
            best_raw = raw_errors + sum(
                _errors_for(balance['pool_raw'][rid], target) for rid in extreme['best_ids'])
            max_diff = worst_conv - worst_raw
            min_diff = best_conv - best_raw
        else:
            max_diff = min_diff = None
            worst_conv = worst_raw = best_conv = best_raw = None
        if not plan.pairable:
            passed, reason = False, '组内待配数量不等，配不齐'
        elif truth_count == 0:
            passed, reason = None, '本档无盲样真值'
        else:
            passed = max_diff < 0
            reason = '换算在所有可行配对下均严格优于原读数' if passed else '存在换算不优于原读数的可行配对'
        stats[target] = {
            'passed': passed, 'reason': reason, 'truth_count': truth_count,
            'worst_raw_errors': worst_raw, 'worst_conv_errors': worst_conv,
            'best_raw_errors': best_raw, 'best_conv_errors': best_conv,
            'max_diff': max_diff, 'min_diff': min_diff, 'pairable': plan.pairable,
        }
    return stats


def analyze_group(plan: GroupPlan, mapping: QuantileMap, fine: float, coarse: float) -> dict:
    return {
        'group': plan.group,
        'fixed_pairs': len(plan.fixed),
        'pool_test': len(plan.pool_test),
        'pool_reference': len(plan.pool_reference),
        'pairable': plan.pairable,
        'grades': grade_stats(plan, mapping, fine, coarse),
    }


def group_readings(readings) -> dict[str, list[PairReading]]:
    groups: dict[str, list[PairReading]] = {}
    for reading in readings:
        groups.setdefault(reading.group, []).append(reading)
    return groups


def analyze_set(readings, mapping: QuantileMap, fine: float, coarse: float) -> dict:
    """一套读数按组做一对一配对，再按参考档汇总错档数。

    组内配对互相独立，某档的最不利差值等于各组该档最不利差值之和；只要有一组
    配不齐，整套该档即算不过。
    """
    groups = group_readings(readings)
    per_group = [analyze_group(plan_group(groups[name]), mapping, fine, coarse)
                 for name in sorted(groups)]
    pairable = bool(per_group) and all(group['pairable'] for group in per_group)
    grades = {}
    for target in GRADES:
        truth_count = sum(group['grades'][target]['truth_count'] for group in per_group)
        if not pairable:
            grades[target] = {'passed': False, 'pairable': False, 'truth_count': truth_count,
                              'max_diff': None, 'min_diff': None,
                              'failing_groups': [group['group'] for group in per_group]}
            continue
        max_diff = sum(group['grades'][target]['max_diff'] for group in per_group)
        min_diff = sum(group['grades'][target]['min_diff'] for group in per_group)
        passed = truth_count > 0 and max_diff < 0
        grades[target] = {
            'passed': passed,
            'pairable': True,
            'truth_count': truth_count,
            'max_diff': max_diff,
            'min_diff': min_diff,
            'failing_groups': [] if passed else [
                group['group'] for group in per_group
                if group['grades'][target]['truth_count'] > 0
                and group['grades'][target]['max_diff'] >= 0],
        }
    return {'groups': per_group, 'grades': grades}


def _slot(reading: PairReading):
    """袋标读数的落位键：同组、同台、同袋标视为同一袋位。"""
    return (reading.group, reading.bench, reading.bag)


def build_sets(blind):
    """原登记与晚到各成一套；无晚到记录时只有原登记一套。

    晚到袋标记录按「同组、同台、同袋标」的袋位覆盖原登记，其余原样保留，
    因此原登记照原样计一次，晚到覆盖后再计一次，两套互不纠正。晚到必须带袋标，
    无袋标的原登记读数不会被覆盖。
    """
    original = [r for r in blind if r.source == ORIGINAL]
    late = [r for r in blind if r.source == LATE]
    sets = [{'key': 'original', 'label': '原登记', 'readings': original}]
    if late:
        overrides = {_slot(r): r for r in late}
        merged = [overrides.pop(_slot(r), r) if r.bag else r for r in original]
        merged.extend(overrides.values())
        sets.append({'key': 'late', 'label': '晚到袋标', 'readings': merged})
    return sets


def combine_sets(set_reports) -> dict:
    """各套取交集：两套都过的档照常领，有一套不过就停领。"""
    combined = {}
    for target in GRADES:
        passed = bool(set_reports) and all(report['grades'][target]['passed'] for report in set_reports)
        combined[target] = {
            'passed': passed,
            'status': 'pass' if passed else 'stop',
            'sets': {report['key']: report['grades'][target]['passed'] for report in set_reports},
        }
    return combined


def analyze(study: PairStudy, options: dict) -> dict:
    """完整验收：拟合分位映射、逐套逐档判定、给待分档读数挂验收结果。"""
    config = validate_options(options)
    fine, coarse = config['fine_cut_um'], config['coarse_cut_um']
    mapping = QuantileMap(Histogram.fit(study.baseline[TEST]), Histogram.fit(study.baseline[REFERENCE]))

    set_reports = []
    for entry in build_sets(study.blind):
        report = analyze_set(entry['readings'], mapping, fine, coarse)
        set_reports.append({'key': entry['key'], 'label': entry['label'],
                            'readings': len(entry['readings']), **report})
    combined = combine_sets(set_reports)

    items = []
    for reading in study.transfer:
        converted = mapping.convert(reading.d50_um)
        converted_grade = (grade(converted.reference_um, fine, coarse)
                           if converted.status == MAPPED and converted.reference_um is not None else None)
        acceptance = combined[converted_grade]['status'] if converted_grade else 'not_gradable'
        items.append({
            'sample_id': reading.reading_id,
            'group': reading.group,
            'test_d50_um': reading.d50_um,
            'empirical_percentile': converted.percentile,
            'aligned_d50_um': converted.reference_um,
            'raw_grade': grade(reading.d50_um, fine, coarse),
            'converted_grade': converted_grade,
            'acceptance': acceptance,
        })

    return {
        'metrics': {
            'blind_readings': len(study.blind),
            'sets': len(set_reports),
            'transfer_items': len(items),
            'graded_items': sum(1 for item in items if item['converted_grade'] is not None),
            'passing_grades': sum(1 for value in combined.values() if value['passed']),
        },
        'acceptance': combined,
        'sets': set_reports,
        'items': items,
        'details': {
            'options': config,
            'sets': [report['key'] for report in set_reports],
            'formula': '参考台经验逆累积分布（待校准台经验累积分布（D50）），再套参考档界',
            'gate': '每个可行配对下换算错档数须严格少于原读数，两套都过才准领料',
        },
    }
