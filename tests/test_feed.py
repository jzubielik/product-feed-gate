from datetime import UTC, datetime
from decimal import Decimal

from lxml import etree

from product_feed_gate import feed

CREATED = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)
SUPPLIERS = [feed.Supplier(id="demo-partner", name="Demo Partner")]


def product(**changes) -> feed.Product:
    fields = dict(
        id="P-1",
        partner="demo-partner",
        changed=CREATED,
        language="de",
        name="Lässige Sommershorts für Herren",
        description="Leichte Shorts.",
        brand="Demo",
        category="Apparel & Accessories > Clothing > Shorts > Jogger Shorts",
        attributes={"color": "blau"},
        images=["http://catalog-mock:8080/media/P-1-1.jpg"],
        articles=[
            feed.Article(
                id="P-1-M",
                ean="2001234567893",
                variants={"size": "M"},
                sale=Decimal("29.90"),
                regular=Decimal("49.90"),
                currency="EUR",
                stock=3,
            )
        ],
    )
    fields.update(changes)
    return feed.Product(**fields)


def test_feed_matches_schema():
    document = feed.build(
        SUPPLIERS, [product(), product(id="P-2", description=None, images=[])], CREATED
    )
    assert feed.validation_errors(document) == []


def test_texts_carry_their_language():
    root = etree.fromstring(feed.build(SUPPLIERS, [product()], CREATED))
    assert root.find("products/product/name").get(feed.XML_LANG) == "de"
    assert root.find("products/product/description").get(feed.XML_LANG) == "de"


def test_product_without_name_is_rejected():
    root = etree.fromstring(feed.build(SUPPLIERS, [product()], CREATED))
    name = root.find("products/product/name")
    name.getparent().remove(name)
    assert feed.validation_errors(etree.tostring(root))


def test_duplicate_product_ids_are_rejected():
    document = feed.build(SUPPLIERS, [product(), product()], CREATED)
    assert any("Duplicate" in e for e in feed.validation_errors(document))


def test_product_of_an_unknown_partner_is_rejected():
    document = feed.build(SUPPLIERS, [product(partner="someone-else")], CREATED)
    assert feed.validation_errors(document)
