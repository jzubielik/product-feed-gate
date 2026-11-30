import json
from pathlib import Path

import pytest
from lxml import etree
from PIL import Image

from product_feed_gate import ean, feed, generate, sets, source


def cached(tmp_path: Path, row: int, title: str, description: str, category: str, colour: str):
    image = tmp_path / f"{row}.jpg"
    Image.new("RGB", (8, 8), colour).save(image)
    return source.SourceProduct(row, title, description, "Brand", category, image)


@pytest.fixture
def products(tmp_path):
    return {
        1: cached(tmp_path, 1, "Shorts", "Linen shorts.", "A > Clothing > Shorts", "green"),
        2: cached(tmp_path, 2, "Costume Rosso", "Costume Rosso, rossore.", "A > Swim", "red"),
        3: cached(tmp_path, 3, "Bottle", "Baby bottle.", "B > Feeding", "white"),
    }


ENTRIES = [
    sets.Entry(1, "en", "wrong_category", "A > Clothing > Outerwear"),
    sets.Entry(2, "it", "color_change", "Rosso>Blu"),
    sets.Entry(3, "en", "image_swap", "1"),
]


def products_by_id(out: Path) -> dict[str, etree._Element]:
    root = etree.parse(str(out / "catalog.xml")).getroot()
    return {p.get("id"): p for p in root.iterfind("products/product")}


def test_defects_are_applied_and_feeds_are_valid(tmp_path, products):
    out = tmp_path / "out"
    generate.generate(ENTRIES, products, out)
    found = products_by_id(out)

    assert found["P-1"].findtext("categories/category") == "A > Clothing > Outerwear"
    assert found["P-2"].findtext("name") == "Costume Blu"
    assert found["P-2"].findtext("description") == "Costume Blu, rossore."
    assert (out / "media/P-3-1.jpg").read_bytes() == products[1].image.read_bytes()
    assert found["P-2"].find("name").get(feed.XML_LANG) == "it"
    assert feed.validation_errors((out / "catalog.xml").read_bytes()) == []
    assert {p.get("partner") for p in found.values()} == {"demo-partner-a", "demo-partner-b"}


def test_missing_description_and_wrong_ean(tmp_path, products):
    out = tmp_path / "out"
    entries = [
        sets.Entry(1, "en", "description_missing", ""),
        sets.Entry(3, "en", "ean_invalid", ""),
    ]
    generate.generate(entries, products, out)
    found = products_by_id(out)

    assert found["P-1"].find("description") is None
    assert not ean.is_valid(found["P-3"].findtext("articles/article/ean"))


def attributes(product: etree._Element) -> dict:
    return {a.get("key"): a.text for a in product.iterfind("attributes/attribute")}


def test_every_product_names_a_manufacturer_in_the_eu_and_keeps_its_text(tmp_path, products):
    out = tmp_path / "out"
    generate.generate([sets.Entry(1, "de", "", "")], products, out)
    product = products_by_id(out)["P-1"]
    assert attributes(product) == generate.IN_THE_EU
    assert ", Germany" in attributes(product)["manufacturer_address"]
    assert product.findtext("description") == "Linen shorts."
    assert feed.validation_errors((out / "catalog.xml").read_bytes()) == []


def test_missing_safety_information_names_a_manufacturer_outside_the_eu_alone(tmp_path, products):
    out = tmp_path / "out"
    generate.generate([sets.Entry(1, "en", "safety_info_missing", "")], products, out)
    key = json.loads((out / "answer_key.json").read_text())[0]
    assert attributes(products_by_id(out)["P-1"]) == generate.OUTSIDE_THE_EU
    assert ", China" in generate.OUTSIDE_THE_EU["manufacturer_address"]
    assert key["expected_finding"] == "safety_info_missing"


def test_doubtful_safety_information_gives_a_placeholder_for_the_manufacturer(tmp_path, products):
    out = tmp_path / "out"
    generate.generate([sets.Entry(1, "en", "safety_info_doubtful", "")], products, out)
    key = json.loads((out / "answer_key.json").read_text())[0]
    assert attributes(products_by_id(out)["P-1"]) == {
        **generate.IN_THE_EU,
        "manufacturer_name": "see packaging",
    }
    assert key["expected_finding"] == "safety_info_doubtful"


def test_doubtful_safety_information_takes_the_field_and_value_given(tmp_path, products):
    out = tmp_path / "out"
    entry = sets.Entry(1, "en", "safety_info_doubtful", "manufacturer_address=10115 Berlin")
    generate.generate([entry], products, out)
    assert attributes(products_by_id(out)["P-1"]) == {
        **generate.IN_THE_EU,
        "manufacturer_address": "10115 Berlin",
    }


def test_wrong_language_is_declared_and_the_text_kept(tmp_path, products):
    out = tmp_path / "out"
    generate.generate([sets.Entry(1, "en", "language_wrong", "it")], products, out)
    product = products_by_id(out)["P-1"]
    key = json.loads((out / "answer_key.json").read_text())[0]

    assert [product.find(f).get(feed.XML_LANG) for f in ("name", "description")] == ["it", "it"]
    assert product.findtext("description") == "Linen shorts."
    assert key["expected_finding"] == "language_mismatch"


def test_answer_key_records_truth(tmp_path, products):
    out = tmp_path / "out"
    generate.generate(ENTRIES, products, out)
    key = {a["product_id"]: a for a in json.loads((out / "answer_key.json").read_text())}

    assert key["P-1"]["expected_finding"] == "category_suspicious"
    assert key["P-1"]["true_category"] == "A > Clothing > Shorts"
    assert key["P-3"]["expected_finding"] == "image_mismatch:different_product"


def test_two_runs_give_identical_files(tmp_path, products):
    first, second = tmp_path / "first", tmp_path / "second"
    generate.generate(ENTRIES, products, first)
    generate.generate(ENTRIES, products, second)
    files = sorted(p.relative_to(first) for p in first.rglob("*") if p.is_file())
    assert files
    assert all((first / f).read_bytes() == (second / f).read_bytes() for f in files)


def test_unknown_defect_is_rejected(tmp_path, products):
    with pytest.raises(ValueError, match="unknown defect"):
        generate.generate([sets.Entry(1, "en", "typo", "")], products, tmp_path / "out")


def test_corrected_products_carry_the_later_date(tmp_path, products):
    corrections = [sets.Entry(1, "en", "", ""), sets.Entry(2, "it", "color_change", "Rosso>Verde")]
    entries, changed = sets.corrected(ENTRIES, corrections)
    out = tmp_path / "out"
    generate.generate(entries, products, out, changed_rows=frozenset(changed))
    by_id = products_by_id(out)
    assert by_id["P-1"].get("changed") == generate.CORRECTED.isoformat()
    assert by_id["P-2"].get("changed") == generate.CORRECTED.isoformat()
    assert by_id["P-3"].get("changed") == generate.CREATED.isoformat()
    assert by_id["P-1"].findtext("categories/category") == "A > Clothing > Shorts"
    assert "Verde" in by_id["P-2"].findtext("name")
    root = etree.parse(str(out / "catalog.xml")).getroot()
    assert root.get("created") == generate.CORRECTED.isoformat()


def test_correction_equal_to_the_entry_changes_nothing():
    entries, changed = sets.corrected(ENTRIES, [ENTRIES[0]])
    assert (entries, changed) == (ENTRIES, set())


def test_correction_of_an_unknown_row_is_rejected():
    with pytest.raises(ValueError):
        sets.corrected(ENTRIES, [sets.Entry(9, "en", "", "")])


def test_output_directory_is_emptied_but_kept(tmp_path, products):
    out = tmp_path / "out"
    generate.generate(ENTRIES, products, out)
    (out / "stale.txt").write_text("old")
    inode = out.stat().st_ino
    generate.generate(ENTRIES[:1], products, out)
    assert out.stat().st_ino == inode
    assert not (out / "stale.txt").exists()
    assert sorted(p.name for p in (out / "media").iterdir()) == ["P-1-1.jpg"]
