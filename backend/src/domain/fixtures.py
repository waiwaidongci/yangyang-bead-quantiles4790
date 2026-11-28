"""Seed data for the simulated 澄砂磨料 glass-bead QA team."""

from .spec import (
    BASELINE,
    BLIND,
    COLUMNS,
    ORIGINAL,
    PAIRING_COLUMNS,
    REFERENCE,
    TEST,
    TRANSFER,
)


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


def pairing_rows() -> list[dict[str, str]]:
    """盲样配对验收演示台账。

    两台基线直方图与 demo_rows 相同；盲样分两组：G1 十二袋全部带袋标（B01–B12），
    配对固定，G2 四对只知同组、无袋标，需组内一对一。晚到袋标 B10、B12 各补一条
    待校准台读数，构成“晚到覆盖原登记”的第二套。
    """
    rows = []
    for row in demo_rows():
        if row["stage"] != BASELINE:
            continue
        rows.append(_pair_entry(BASELINE, row["bench"], "BASE", "", "", row["lower_um"], row["upper_um"],
                                row["bead_count"], "", source=""))
    for code, test, reference in (
        ("01", 108, 119), ("02", 126, 140), ("03", 141, 157),
        ("04", 150, 168), ("05", 161, 180), ("06", 175, 197),
        ("07", 183, 205), ("08", 196, 217), ("09", 205, 224),
        ("10", 224, 244), ("11", 74, 86), ("12", 236, 253),
    ):
        bag = f"B{code}"
        rows.append(_pair_entry(BLIND, TEST, "G1", bag, f"G1-T{code}", "", "", "", test))
        rows.append(_pair_entry(BLIND, REFERENCE, "G1", bag, f"G1-R{code}", "", "", "", reference))
    for index, (test, reference) in enumerate(
        ((141, 157), (150, 168), (161, 180), (108, 119)), start=1
    ):
        rows.append(_pair_entry(BLIND, TEST, "G2", "", f"G2-T{index:02d}", "", "", "", test))
        rows.append(_pair_entry(BLIND, REFERENCE, "G2", "", f"G2-R{index:02d}", "", "", "", reference))
    # 晚到袋标：覆盖 G1 的 B10、B12 待校准台读数（source=late）。
    rows.append(_pair_entry(BLIND, TEST, "G1", "B10", "G1-T10-late", "", "", "", 251, source="late"))
    rows.append(_pair_entry(BLIND, TEST, "G1", "B12", "G1-T12-late", "", "", "", 250, source="late"))
    for suffix, diameter in (
        ("01", 122), ("02", 151), ("03", 201), ("04", 191),
        ("05", 75), ("06", 249), ("07", 239),
    ):
        rows.append(_pair_entry(TRANSFER, TEST, "LOT-1129", "", f"GB-1129-{suffix}", "", "", "", diameter))
    return rows


def _entry(stage: str, bench: str, sample: str, *, lower: int | str = "", upper: int | str = "",
           count: int | str = "", diameter: int | str = "") -> dict[str, str]:
    return dict(zip(COLUMNS, map(str, (stage, bench, sample, lower, upper, count, diameter)), strict=True))


def _pair_entry(stage: str, bench: str, group: str, bag: str, reading_id: str,
                lower: int | str = "", upper: int | str = "", count: int | str = "",
                diameter: int | str = "", *, source: str = ORIGINAL) -> dict[str, str]:
    return dict(zip(PAIRING_COLUMNS, map(str, (stage, bench, group, bag, reading_id, lower, upper,
                                               count, diameter, source)), strict=True))
