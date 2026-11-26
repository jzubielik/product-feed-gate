"""Test sets: dataset rows, their language and the defect to insert (empty if clean)."""

import csv
from dataclasses import dataclass
from pathlib import Path

EVAL = Path("data/eval.csv")


@dataclass(frozen=True)
class Entry:
    row: int
    lang: str
    defect: str
    value: str


def read(path: Path) -> list[Entry]:
    with path.open(encoding="utf-8") as f:
        return [Entry(int(r["row"]), r["lang"], r["defect"], r["value"]) for r in csv.DictReader(f)]


def rows_needed(entries: list[Entry]) -> list[int]:
    """Rows of the set plus rows whose image is swapped into another product."""
    swapped = {int(e.value) for e in entries if e.defect == "image_swap"}
    return sorted({e.row for e in entries} | swapped)


def corrected(entries: list[Entry], corrections: list[Entry]) -> tuple[list[Entry], set[int]]:
    """The set after a partner's corrections, and the rows the corrections change."""
    by_row = {c.row: c for c in corrections}
    unknown = set(by_row) - {e.row for e in entries}
    if unknown:
        raise ValueError(f"corrections for rows not in the set: {sorted(unknown)}")
    result = [by_row.get(e.row, e) for e in entries]
    return result, {c.row for e, c in zip(entries, result, strict=True) if e != c}
