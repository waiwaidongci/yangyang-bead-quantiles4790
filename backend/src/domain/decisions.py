"""Apply reference sieve cutoffs and route unsupported or borderline readings."""

from dataclasses import dataclass

from .fitting import OUTSIDE_CALIBRATION, REFERENCE_GAP, SOURCE_GAP, Mapping
from .spec import COARSE, FINE, MEDIUM

GRADED = "graded"
SPARSE_TAIL = "sparse_tail"
GRADE_AMBIGUOUS = "grade_ambiguous"

_UNSUPPORTED = {
    OUTSIDE_CALIBRATION: ("待校准台 D50 超出有珠粒的校准范围", "改送参考台实测，并补采该粒径段基线"),
    SOURCE_GAP: ("待校准台 D50 落在无珠粒的校准空档", "改送参考台实测，补采待校准台空档"),
    REFERENCE_GAP: ("同分位落在参考台的校准空档", "在参考台复筛，补采该粒径段的参考基线"),
}


@dataclass(frozen=True)
class GradeDecision:
    status: str
    provisional_grade: str | None
    recommended_grade: str | None
    reason: str
    next_action: str


def grade(diameter: float, fine_cut: float, coarse_cut: float) -> str:
    if diameter < fine_cut:
        return FINE
    if diameter < coarse_cut:
        return MEDIUM
    return COARSE


def decide(mapping: Mapping, fine_cut: float, coarse_cut: float, tail_fraction: float,
           ambiguity_um: float) -> GradeDecision:
    if mapping.status in _UNSUPPORTED:
        return GradeDecision(mapping.status, None, None, *_UNSUPPORTED[mapping.status])

    percentile = mapping.percentile
    diameter = mapping.reference_um
    assert percentile is not None and diameter is not None
    provisional = grade(diameter, fine_cut, coarse_cut)
    if percentile < tail_fraction or percentile > 1 - tail_fraction:
        return GradeDecision(SPARSE_TAIL, provisional, None, "落在基线低覆盖尾段",
                             "送参考台实测确认，补采同方向尾段样本")
    if ambiguity_um > 0 and min(abs(diameter - fine_cut), abs(diameter - coarse_cut)) <= ambiguity_um:
        return GradeDecision(GRADE_AMBIGUOUS, provisional, None, "换算 D50 接近参考档界",
                             "用档界两侧的参考筛网复筛后定档")
    return GradeDecision(GRADED, provisional, provisional, "换算 D50 在有效校准区且远离复核带",
                         "按参考台口径登记分档")
