from pathlib import Path

from product_feed_gate import sets

DATA = Path(__file__).parent.parent / "data"


def test_reads_rows_languages_and_defects(tmp_path):
    path = tmp_path / "set.csv"
    path.write_text("row,lang,defect,value\n9064,de,,\n6646,en,image_swap,575\n", encoding="utf-8")

    assert sets.read(path) == [
        sets.Entry(9064, "de", "", ""),
        sets.Entry(6646, "en", "image_swap", "575"),
    ]


def test_rows_needed_include_swapped_images():
    entries = [sets.Entry(9064, "de", "", ""), sets.Entry(6646, "en", "image_swap", "575")]
    assert sets.rows_needed(entries) == [575, 6646, 9064]


def test_demo_set_draws_only_on_evaluation_products():
    eval_rows = {e.row for e in sets.read(DATA / "eval.csv")}
    assert set(sets.rows_needed(sets.read(DATA / "demo.csv"))) <= eval_rows
