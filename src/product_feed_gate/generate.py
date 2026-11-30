"""Builds the channel feed, its images and the answer key from cached products and a test set."""

import argparse
import json
import random
import re
import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from product_feed_gate import ean, feed, sets, source

MEDIA_BASE = "http://feed-mock:8080/media"
CREATED = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)
# When the partner sends corrected products: two days after the first feed.
CORRECTED = datetime(2026, 11, 27, 8, 0, tzinfo=UTC)
SEED = 20261125
PARTNERS = [
    feed.Supplier(id="demo-partner-a", name="Demo Partner A"),
    feed.Supplier(id="demo-partner-b", name="Demo Partner B"),
]
EXPECTED = {
    "": None,
    "wrong_category": "category_suspicious",
    "image_swap": "image_mismatch:different_product",
    "color_change": "image_mismatch:different_color",
    "description_missing": "field_missing:description",
    "ean_invalid": "ean_invalid",
    "language_wrong": "language_mismatch",
    "safety_info_missing": "safety_info_missing",
    "safety_info_doubtful": "safety_info_doubtful",
}

# Product safety information (GPSR, Regulation (EU) 2023/988, Article 19) as feed attributes. The
# companies and addresses are made up.
IN_THE_EU = {
    "manufacturer_name": "Demo Apparel GmbH",
    "manufacturer_address": "Beispielstraße 1, 10115 Berlin, Germany",
    "manufacturer_contact": "safety@demo-apparel.example",
}
OUTSIDE_THE_EU = {
    "manufacturer_name": "Harbour Light Trading Co., Ltd.",
    "manufacturer_address": "88 Harbour Road, Ningbo 315000, China",
    "manufacturer_contact": "www.harbour-light.example",
}


def safety_info(entry: sets.Entry) -> dict[str, str]:
    """The attributes of the entry; a doubtful one may name its field and value: "field=value"."""
    if entry.defect == "safety_info_doubtful" and entry.value:
        field, value = entry.value.split("=", 1)
        return {**IN_THE_EU, field: value}
    return SAFETY_INFO.get(entry.defect, IN_THE_EU)


SAFETY_INFO = {
    "safety_info_missing": OUTSIDE_THE_EU,
    "safety_info_doubtful": {**IN_THE_EU, "manufacturer_name": "see packaging"},
}


def replace_word(text: str, old: str, new: str) -> str:
    return re.sub(rf"\b{re.escape(old)}\b", new, text)


def _article(product_id: str, rng: random.Random, wrong_ean: bool) -> feed.Article:
    code = ean.internal_ean(rng)
    regular = Decimal(rng.randrange(1990, 8990, 100)) / 100
    return feed.Article(
        id=f"{product_id}-1",
        ean=ean.with_wrong_check_digit(code) if wrong_ean else code,
        variants={"size": rng.choice(["XS", "S", "M", "L", "XL"])},
        sale=(regular * Decimal("0.6")).quantize(Decimal("0.01")),
        regular=regular,
        currency="EUR",
        stock=rng.randint(1, 40),
    )


def generate(
    entries: list[sets.Entry],
    products: dict[int, source.SourceProduct],
    out_dir: Path,
    media_base: str = MEDIA_BASE,
    changed_rows: frozenset[int] = frozenset(),
) -> list[dict]:
    """Writes the feed; products in changed_rows carry the later date of a correction."""
    # Emptied, not removed: a running feed mock has this directory mounted.
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.iterdir():
        shutil.rmtree(old) if old.is_dir() else old.unlink()
    (out_dir / "media").mkdir()
    feed_products: list[feed.Product] = []
    answers = []
    for index, entry in enumerate(entries):
        original = products[entry.row]
        partner = PARTNERS[index % len(PARTNERS)]
        product_id = f"P-{entry.row}"
        rng = random.Random(f"{SEED}:{entry.row}")
        name, description, category = original.title, original.description, original.category
        image_row = entry.row
        language = entry.lang
        if entry.defect == "wrong_category":
            category = entry.value
        elif entry.defect == "image_swap":
            image_row = int(entry.value)
        elif entry.defect == "color_change":
            old, new = entry.value.split(">")
            name, description = replace_word(name, old, new), replace_word(description, old, new)
        elif entry.defect == "description_missing":
            description = ""
        elif entry.defect == "language_wrong":
            language = entry.value
        elif entry.defect not in EXPECTED:
            raise ValueError(f"row {entry.row}: unknown defect {entry.defect!r}")

        image_name = f"{product_id}-1.jpg"
        shutil.copyfile(products[image_row].image, out_dir / "media" / image_name)
        feed_products.append(
            feed.Product(
                id=product_id,
                partner=partner.id,
                changed=CORRECTED if entry.row in changed_rows else CREATED,
                language=language,
                name=name,
                description=description or None,
                brand=original.brand or None,
                category=category,
                images=[f"{media_base}/{image_name}"],
                articles=[_article(product_id, rng, entry.defect == "ean_invalid")],
                attributes=safety_info(entry),
            )
        )
        answers.append(
            {
                "product_id": product_id,
                "partner_id": partner.id,
                "row": entry.row,
                "defect": entry.defect or None,
                "value": entry.value or None,
                "expected_finding": EXPECTED[entry.defect],
                "true_category": original.category,
                "true_image_row": entry.row,
            }
        )

    document = feed.build(PARTNERS, feed_products, CORRECTED if changed_rows else CREATED)
    errors = feed.validation_errors(document)
    if errors:
        raise ValueError(f"feed does not match the schema: {errors}")
    (out_dir / "catalog.xml").write_bytes(document)
    (out_dir / "answer_key.json").write_text(
        json.dumps(answers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return answers


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("set", type=Path, help="test set CSV")
    parser.add_argument("--out", type=Path, default=Path("out/feed"))
    parser.add_argument("--media-base", default=MEDIA_BASE)
    parser.add_argument("--corrections", type=Path, help="CSV of the partner's corrected rows")
    args = parser.parse_args(argv)

    entries = sets.read(args.set)
    changed: set[int] = set()
    if args.corrections:
        entries, changed = sets.corrected(entries, sets.read(args.corrections))
    products = {p.row: p for p in source.fetch_all(sets.rows_needed(entries), source.CACHE_DIR)}
    answers = generate(entries, products, args.out, args.media_base, frozenset(changed))
    defective = sum(1 for a in answers if a["defect"])
    corrections = f", {len(changed)} corrected" if args.corrections else ""
    print(
        f"{len(answers)} products ({defective} with a defect{corrections}) "
        f"from {args.set} in {args.out}"
    )


if __name__ == "__main__":
    main()
