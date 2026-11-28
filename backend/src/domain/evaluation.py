"""Evaluate a fixed baseline map with blind pairs and produce the grading queue."""

from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json
from statistics import fmean

from .decisions import GRADED, SPARSE_TAIL, decide, grade
from .fitting import Histogram, QuantileMap
from .records import Bin, Reading, assemble, parse_rows
from .spec import BLIND, PROJECT, REFERENCE, TEST, TRANSFER, validate_options


def _summary(items: list[dict], value_key: str, grade_key: str) -> dict:
    errors = [item[value_key] - item["reference_d50_um"] for item in items]
    matches = sum(item[grade_key] == item["reference_grade"] for item in items)
    count = len(items)
    return {
        "pairs": count,
        "mae_um": fmean(map(abs, errors)) if count else None,
        "bias_um": fmean(errors) if count else None,
        "grade_matches": matches,
        "grade_agreement": matches / count if count else None,
    }


def _histogram_details(histogram: Histogram) -> dict:
    return {
        "sample_id": histogram.sample_id,
        "bead_count": histogram.bead_count,
        "support_um": list(histogram.support_um),
        "occupied_bins": [asdict(interval) for interval in histogram.intervals],
    }


def analyze(rows: list[Bin | Reading] | list[dict[str, str]], options: dict) -> dict:
    """Fit from baseline only, score the blind pairs, and transfer new readings."""
    config = validate_options(options)
    if not isinstance(rows, list) or not rows:
        raise ValueError("分析至少需要一行记录")
    if all(isinstance(row, dict) for row in rows):
        rows = parse_rows(rows)
    elif not all(isinstance(row, (Bin, Reading)) for row in rows):
        raise ValueError("分析数据须来自 parse_rows 或使用同一 CSV 行格式")
    study = assemble(rows)
    mapping = QuantileMap(Histogram.fit(study.baseline[TEST]), Histogram.fit(study.baseline[REFERENCE]))
    fine_cut, coarse_cut = config["fine_cut_um"], config["coarse_cut_um"]
    blind = []
    queue = []
    for stage, samples in (
        (BLIND, [(sample, *reading) for sample, reading in sorted(study.blind.items())]),
        (TRANSFER, [(sample, reading, None) for sample, reading in sorted(study.transfer.items())]),
    ):
        output = blind if stage == BLIND else queue
        for sample, diameter, reference in samples:
            converted = mapping.convert(diameter)
            verdict = decide(converted, fine_cut, coarse_cut, config["tail_fraction"], config["ambiguity_um"])
            output.append({
                "stage": stage,
                "sample_id": sample,
                "test_d50_um": diameter,
                "reference_d50_um": reference,
                "empirical_percentile": converted.percentile,
                "aligned_d50_um": converted.reference_um,
                "raw_grade": grade(diameter, fine_cut, coarse_cut),
                "reference_grade": grade(reference, fine_cut, coarse_cut) if reference is not None else None,
                **asdict(verdict),
            })

    # Compare both methods on identical pairs. Ambiguity affects routing, not
    # the nominal grade or numerical error used for the calibration benchmark.
    comparable = [item for item in blind if item["aligned_d50_um"] is not None and item["status"] != SPARSE_TAIL]
    raw_all = _summary(blind, "test_d50_um", "raw_grade")
    raw_paired = _summary(comparable, "test_d50_um", "raw_grade")
    aligned_paired = _summary(comparable, "aligned_d50_um", "provisional_grade")
    queue_statuses = Counter(item["status"] for item in queue)
    blind_statuses = Counter(item["status"] for item in blind)
    input_lines = sorted(json.dumps(asdict(row), ensure_ascii=False, sort_keys=True) for row in rows)
    return {
        "metrics": {
            "blind_pairs": len(blind),
            "comparable_pairs": len(comparable),
            "comparison_coverage": len(comparable) / len(blind),
            "raw_mae_um": raw_paired["mae_um"],
            "aligned_mae_um": aligned_paired["mae_um"],
            "raw_grade_agreement": raw_paired["grade_agreement"],
            "aligned_grade_agreement": aligned_paired["grade_agreement"],
            "transfer_samples": len(queue),
            "transfer_graded": queue_statuses[GRADED],
            "transfer_review": len(queue) - queue_statuses[GRADED],
        },
        "items": queue + blind,
        "details": {
            "title": PROJECT["title"],
            "method": PROJECT["method"],
            "options": config,
            "input_sha256": sha256("\n".join(input_lines).encode("utf-8")).hexdigest(),
            "calibration": {
                TEST: _histogram_details(mapping.test),
                REFERENCE: _histogram_details(mapping.reference),
                "formula": "参考台经验逆累积分布（待校准台经验累积分布（D50））",
                "assumption": "两台的基线珠粒来自粒径构成可比的总体，区间内按粒径均匀分布",
                "support_policy": "超出有珠粒区间的边界时禁止外推。空档和低覆盖尾段转参考台复验。",
            },
            "grading": {
                "cutoff_policy": "D50 达到细档上界即为中档，达到粗档起点即为粗档",
                "ambiguity_policy": "到任一档界的距离不超过复核带宽度时需复筛，两端均包含",
            },
            "blind_comparison": {
                "raw_all_pairs": raw_all,
                "raw_comparable_pairs": raw_paired,
                "aligned_comparable_pairs": aligned_paired,
                "excluded_pairs": len(blind) - len(comparable),
                "status_counts": dict(blind_statuses),
            },
            "transfer_status_counts": dict(queue_statuses),
        },
    }
