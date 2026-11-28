"""Seed data for the simulated 澄砂磨料 glass-bead QA team."""

from .spec import BASELINE, BLIND, COLUMNS, REFERENCE, TEST, TRANSFER


def demo_rows() -> list[dict[str, str]]:
    # Both benches archive separate count histograms from comparable calibration
    # populations. The same percentile spans different widths on the two sieves.
    test_counts = (12, 38, 90, 120, 120, 100, 55, 15)
    reference_counts = (10, 42, 95, 117, 125, 105, 53, 19)
    test_edges = (80, 98, 118, 136, 156, 174, 191, 215, 243)
    reference_edges = (90, 110, 130, 150, 175, 195, 212, 235, 260)
    rows = []
    for bench, lot, edges, counts in (
        (TEST, "BASE-S11", test_edges, test_counts),
        (REFERENCE, "BASE-S07", reference_edges, reference_counts),
    ):
        for lower, upper, count in zip(edges[:-1], edges[1:], counts, strict=True):
            rows.append(_entry(BASELINE, bench, lot, lower=lower, upper=upper, count=count))

    # Coded production aliquots from a later shift. Lab references are recorded
    # independently and opened only after the baseline transformation is fixed.
    for code, test, reference in (
        ("01", 108, 119), ("02", 126, 140), ("03", 141, 157),
        ("04", 150, 168), ("05", 161, 180), ("06", 175, 197),
        ("07", 183, 205), ("08", 196, 217), ("09", 205, 224),
        ("10", 224, 244), ("11", 74, 86), ("12", 236, 253),
    ):
        sample = f"BLD-{code}"
        rows.append(_entry(BLIND, TEST, sample, diameter=test))
        rows.append(_entry(BLIND, REFERENCE, sample, diameter=reference))

    for suffix, diameter in (
        ("01", 122), ("02", 151), ("03", 201), ("04", 191),
        ("05", 75), ("06", 249), ("07", 239),
    ):
        rows.append(_entry(TRANSFER, TEST, f"GB-1129-{suffix}", diameter=diameter))
    return rows


def _entry(stage: str, bench: str, sample: str, *, lower: int | str = "", upper: int | str = "",
           count: int | str = "", diameter: int | str = "") -> dict[str, str]:
    return dict(zip(COLUMNS, map(str, (stage, bench, sample, lower, upper, count, diameter)), strict=True))
