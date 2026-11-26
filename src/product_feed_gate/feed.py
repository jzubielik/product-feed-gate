"""Channel catalogue feed in the project's XML format (schema/catalog-feed.xsd): products of all
partners in one document, each product naming its partner."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from lxml import etree

SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "catalog-feed.xsd"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
VERSION = "1.0"


@dataclass(frozen=True)
class Article:
    id: str
    sale: Decimal
    currency: str
    ean: str | None = None
    regular: Decimal | None = None
    stock: int | None = None
    variants: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Product:
    id: str
    partner: str
    changed: datetime
    language: str
    name: str
    category: str
    articles: list[Article]
    description: str | None = None
    brand: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)
    images: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Supplier:
    id: str
    name: str


def _text(parent: etree._Element, tag: str, value: str, **attrs: str) -> etree._Element:
    element = etree.SubElement(parent, tag, **attrs)
    element.text = value
    return element


def _product(parent: etree._Element, p: Product) -> None:
    node = etree.SubElement(
        parent, "product", id=p.id, partner=p.partner, changed=p.changed.isoformat()
    )
    _text(node, "name", p.name, **{XML_LANG: p.language})
    if p.description:
        _text(node, "description", p.description, **{XML_LANG: p.language})
    if p.brand:
        _text(node, "brand", p.brand)
    categories = etree.SubElement(node, "categories")
    _text(categories, "category", p.category, type="shop")
    if p.attributes:
        attributes = etree.SubElement(node, "attributes")
        for key, value in p.attributes.items():
            _text(attributes, "attribute", value, key=key, **{XML_LANG: p.language})
    if p.images:
        media = etree.SubElement(node, "media")
        for position, url in enumerate(p.images, start=1):
            _text(media, "image", url, sort=str(position))
    articles = etree.SubElement(node, "articles")
    for a in p.articles:
        article = etree.SubElement(articles, "article", id=a.id)
        if a.ean:
            _text(article, "ean", a.ean)
        for key, value in a.variants.items():
            _text(article, "variant", value, key=key)
        price = etree.SubElement(article, "price", currency=a.currency)
        _text(price, "sale", str(a.sale))
        if a.regular is not None:
            _text(price, "regular", str(a.regular))
        if a.stock is not None:
            _text(article, "stock", str(a.stock))


def build(suppliers: list[Supplier], products: list[Product], created: datetime) -> bytes:
    catalog = etree.Element("catalog", version=VERSION, created=created.isoformat())
    suppliers_node = etree.SubElement(catalog, "suppliers")
    for supplier in suppliers:
        supplier_node = etree.SubElement(suppliers_node, "supplier", id=supplier.id)
        _text(supplier_node, "name", supplier.name)
    products_node = etree.SubElement(catalog, "products")
    for p in products:
        _product(products_node, p)
    return etree.tostring(catalog, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def validation_errors(document: bytes) -> list[str]:
    schema = etree.XMLSchema(etree.parse(str(SCHEMA)))
    if schema.validate(etree.fromstring(document)):
        return []
    return [f"line {e.line}: {e.message}" for e in schema.error_log]
