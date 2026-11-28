"""Validate the histogram and reading rows and assemble independent study sets."""

from dataclasses import dataclass

from .spec import BASELINE, BLIND, COLUMNS, MAX_DIAMETER_UM, REFERENCE, TEST, TRANSFER


@dataclass(frozen=True, slots=True)
class Bin:
    bench: str
    sample_id: str
    lower_um: float
    upper_um: float
    bead_count: int


@dataclass(frozen=True, slots=True)
class Reading:
    stage: str
    bench: str
    sample_id: str
    d50_um: float


@dataclass(frozen=True)
class Study:
    baseline: dict[str, list[Bin]]
    blind: dict[str, tuple[float, float]]
    transfer: dict[str, float]


def _diameter(value: str, line: int, field: str) -> float:
    try:
        diameter = float(value)
    except ValueError as exc:
        raise ValueError(f"CSV 第 {line} 行的 {field} 必须为粒径数值") from exc
    if not 0 < diameter <= MAX_DIAMETER_UM:
        raise ValueError(f"CSV 第 {line} 行的 {field} 必须大于 0 且不超过 {MAX_DIAMETER_UM:g} μm")
    return diameter


def parse_rows(raw_rows: list[dict[str, str]]) -> list[Bin | Reading]:
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("CSV 至少需要一行记录")
    parsed = []
    fields = set(COLUMNS)
    for line, raw in enumerate(raw_rows, start=2):
        if not isinstance(raw, dict) or raw.keys() != fields or any(not isinstance(v, str) for v in raw.values()):
            raise ValueError(f"CSV 第 {line} 行必须使用以下文本字段：{', '.join(COLUMNS)}")
        stage, bench, sample, lower, upper, count, diameter = (raw[field].strip() for field in COLUMNS)
        if stage not in (BASELINE, BLIND, TRANSFER) or bench not in (TEST, REFERENCE):
            raise ValueError(f"CSV 第 {line} 行的 stage 或 bench 无效")
        if not sample or len(sample) > 80 or not sample.isprintable():
            raise ValueError(f"CSV 第 {line} 行的 sample_id 须为 1 至 80 个可打印字符")
        if stage == BASELINE:
            if diameter or not count.isascii() or not count.isdecimal() or len(count) > 10:
                raise ValueError(f"CSV 第 {line} 行的基线记录须填写整数 bead_count 并留空 d50_um")
            start = _diameter(lower, line, "lower_um")
            stop = _diameter(upper, line, "upper_um")
            amount = int(count)
            if start >= stop or amount > 1_000_000_000:
                raise ValueError(f"CSV 第 {line} 行的筛孔区间须递增且珠粒数不得超过 10 亿")
            parsed.append(Bin(bench, sample, start, stop, amount))
        else:
            if lower or upper or count:
                raise ValueError(f"CSV 第 {line} 行的样本读数须将三个直方图字段留空")
            if stage == TRANSFER and bench != TEST:
                raise ValueError(f"CSV 第 {line} 行的待转档记录只接受待校准台读数")
            parsed.append(Reading(stage, bench, sample, _diameter(diameter, line, "d50_um")))
    assemble(parsed)
    return parsed


def assemble(rows: list[Bin | Reading]) -> Study:
    baseline: dict[str, list[Bin]] = {TEST: [], REFERENCE: []}
    blind_readings: dict[str, dict[str, float]] = {}
    transfer: dict[str, float] = {}
    stages: dict[str, str] = {}
    for row in rows:
        stage = BASELINE if isinstance(row, Bin) else row.stage
        if stages.setdefault(row.sample_id, stage) != stage:
            raise ValueError(f"样本 {row.sample_id} 重用于不同环节")
        if isinstance(row, Bin):
            baseline[row.bench].append(row)
        elif stage == BLIND:
            pair = blind_readings.setdefault(row.sample_id, {})
            if row.bench in pair:
                raise ValueError(f"盲样 {row.sample_id} 的同台读数重复")
            pair[row.bench] = row.d50_um
        else:
            if row.sample_id in transfer:
                raise ValueError(f"待转档样本 {row.sample_id} 的读数重复")
            transfer[row.sample_id] = row.d50_um

    for bench, bins in baseline.items():
        if len({entry.sample_id for entry in bins}) != 1 or sum(entry.bead_count > 0 for entry in bins) < 2:
            raise ValueError(f"{bench} 台须提供一份基线直方图，至少两个区间的计数为正")
        bins.sort(key=lambda entry: entry.lower_um)
        if any(first.upper_um != second.lower_um for first, second in zip(bins, bins[1:])):
            raise ValueError(f"{bench} 台基线区间须首尾相接，空区间请显式填写 0")

    if not blind_readings:
        raise ValueError("至少需要一组有两台读数的盲样")
    blind = {}
    for sample, pair in blind_readings.items():
        if pair.keys() != {TEST, REFERENCE}:
            raise ValueError(f"盲样 {sample} 缺少另一台读数")
        blind[sample] = (pair[TEST], pair[REFERENCE])
    return Study(baseline, blind, transfer)
