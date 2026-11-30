import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import quote

import pytest
from lxml import etree

from product_feed_gate import feed, feed_mock

OLD = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
NEW = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)


def product(product_id: str, changed: datetime) -> feed.Product:
    article = feed.Article(id=f"{product_id}-1", sale=Decimal("9.90"), currency="EUR")
    return feed.Product(
        id=product_id,
        partner="demo-partner-a",
        changed=changed,
        language="de",
        name="Shorts",
        category="A > B",
        articles=[article],
    )


@pytest.fixture
def base_url(tmp_path):
    suppliers = [feed.Supplier(id="demo-partner-a", name="Demo Partner A")]
    document = feed.build(suppliers, [product("P-1", OLD), product("P-2", NEW)], NEW)
    (tmp_path / "catalog.xml").write_bytes(document)
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "P-1-1.jpg").write_bytes(b"jpeg")
    server = feed_mock.Server(("127.0.0.1", 0), feed_mock.make_handler(tmp_path))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_every_image_of_a_large_feed_fetched_at_once_comes_quickly(base_url):
    def timed(_) -> float:
        start = time.monotonic()
        get(f"{base_url}/media/P-1-1.jpg")
        return time.monotonic() - start

    with ThreadPoolExecutor(100) as pool:
        times = list(pool.map(timed, range(100)))
    assert max(times) < 1


def get(url: str) -> bytes:
    with urllib.request.urlopen(url) as response:
        return response.read()


def product_ids(document: bytes) -> list[str]:
    return [p.get("id") for p in etree.fromstring(document).iterfind("products/product")]


def test_serves_the_whole_feed(base_url):
    document = get(f"{base_url}/feed/products")
    assert product_ids(document) == ["P-1", "P-2"]


def test_changed_since_returns_only_newer_products_and_keeps_the_feed_valid(base_url):
    since = datetime(2026, 11, 22, tzinfo=UTC).isoformat()
    document = get(f"{base_url}/feed/products?changed_since={quote(since)}")
    assert product_ids(document) == ["P-2"]
    assert feed.validation_errors(document) == []


def test_serves_images_and_refuses_paths_outside_media(base_url):
    assert get(f"{base_url}/media/P-1-1.jpg") == b"jpeg"
    with pytest.raises(urllib.error.HTTPError) as error:
        get(f"{base_url}/media/..%2Fcatalog.xml")
    assert error.value.code == 404


@pytest.mark.parametrize(
    ("path", "code"),
    [("/feed/unknown", 404), ("/feed/products?changed_since=x", 400)],
)
def test_errors(base_url, path, code):
    with pytest.raises(urllib.error.HTTPError) as error:
        get(base_url + path)
    assert error.value.code == code
