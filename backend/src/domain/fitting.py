"""Build a monotone equipercentile map from two binned empirical CDFs."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from .records import Bin

MAPPED = "mapped"
OUTSIDE_CALIBRATION = "outside_calibration"
SOURCE_GAP = "source_gap"
REFERENCE_GAP = "reference_gap"


@dataclass(frozen=True)
class Interval:
    lower_um: float
    upper_um: float
    lower_percentile: float
    upper_percentile: float
    bead_count: int


@dataclass(frozen=True)
class Histogram:
    sample_id: str
    bead_count: int
    intervals: tuple[Interval, ...]
    lower_edges: tuple[float, ...]
    upper_percentiles: tuple[float, ...]

    @classmethod
    def fit(cls, bins: list[Bin]) -> "Histogram":
        total = sum(entry.bead_count for entry in bins)
        before = 0
        intervals = []
        for entry in bins:
            if entry.bead_count:
                after = before + entry.bead_count
                intervals.append(Interval(entry.lower_um, entry.upper_um, before / total, after / total, entry.bead_count))
                before = after
        return cls(bins[0].sample_id, total, tuple(intervals),
                   tuple(entry.lower_um for entry in intervals), tuple(entry.upper_percentile for entry in intervals))

    @property
    def support_um(self) -> tuple[float, float]:
        return self.intervals[0].lower_um, self.intervals[-1].upper_um

    def percentile(self, diameter: float) -> tuple[float | None, str]:
        lower, upper = self.support_um
        if not lower <= diameter <= upper:
            return None, OUTSIDE_CALIBRATION
        interval = self.intervals[bisect_right(self.lower_edges, diameter) - 1]
        if diameter > interval.upper_um:
            return interval.upper_percentile, SOURCE_GAP
        if diameter == interval.upper_um:
            return interval.upper_percentile, MAPPED
        fraction = (diameter - interval.lower_um) / (interval.upper_um - interval.lower_um)
        probability = interval.lower_percentile + fraction * (interval.upper_percentile - interval.lower_percentile)
        return probability, MAPPED

    def quantile(self, probability: float) -> float | None:
        index = bisect_left(self.upper_percentiles, probability)
        interval = self.intervals[index]
        if probability == interval.upper_percentile:
            if index + 1 < len(self.intervals) and interval.upper_um < self.intervals[index + 1].lower_um:
                return None  # The empirical CDF is flat across a reference gap at this rank.
            return interval.upper_um
        fraction = (probability - interval.lower_percentile) / (interval.upper_percentile - interval.lower_percentile)
        return interval.lower_um + fraction * (interval.upper_um - interval.lower_um)


@dataclass(frozen=True)
class Mapping:
    percentile: float | None
    reference_um: float | None
    status: str


@dataclass(frozen=True)
class QuantileMap:
    test: Histogram
    reference: Histogram

    def convert(self, diameter: float) -> Mapping:
        probability, status = self.test.percentile(diameter)
        if probability is None or status != MAPPED:
            return Mapping(probability, None, status)
        aligned = self.reference.quantile(probability)
        return Mapping(probability, aligned, REFERENCE_GAP if aligned is None else MAPPED)
