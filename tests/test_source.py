import io
import json
import urllib.error
from email.message import Message

import pytest
from PIL import Image

from product_feed_gate import source


def png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(buffer, "PNG")
    return buffer.getvalue()


def rows_reply(row: int, title: str = "Red hat", image: str | None = "https://img/1") -> bytes:
    data = {
        "product_title": title,
        "product_description": "A red hat.",
        "ground_truth_brand": "Brand",
        "ground_truth_category": "Apparel & Accessories > Clothing Accessories > Hats",
        "product_image": {"src": image} if image else None,
    }
    return json.dumps({"rows": [{"row_idx": row, "row": data}]}).encode()


def too_many_requests(retry_after: str | None) -> urllib.error.HTTPError:
    headers = Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://x", 429, "Too Many Requests", headers, None)


class FakeHttp:
    def __init__(self, replies: dict[str, list]):
        self.replies = replies
        self.calls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        key = "rows" if url.startswith(source.ROWS_URL) else url
        reply = self.replies[key].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_downloads_product_and_shrinks_image(tmp_path):
    http = FakeHttp({"rows": [rows_reply(7)], "https://img/1": [png(1600, 800)]})

    [product] = source.fetch_all([7], tmp_path, http=http, sleep=lambda s: None)

    assert product.title == "Red hat"
    assert product.category.endswith("> Hats")
    assert Image.open(product.image).size == (512, 256)
    assert "offset=7" in http.calls[0]


def test_second_run_uses_cache_without_network(tmp_path):
    http = FakeHttp({"rows": [rows_reply(7)], "https://img/1": [png(10, 10)]})
    source.fetch_all([7], tmp_path, http=http, sleep=lambda s: None)

    def no_network(url):
        raise AssertionError(f"unexpected request: {url}")

    [product] = source.fetch_all([7], tmp_path, http=no_network, sleep=lambda s: None)
    assert product.title == "Red hat"


def test_retries_after_429_using_retry_after(tmp_path):
    http = FakeHttp(
        {
            "rows": [too_many_requests("3"), too_many_requests(None), rows_reply(7)],
            "https://img/1": [png(10, 10)],
        }
    )
    sleeps: list[float] = []

    source.fetch_all([7], tmp_path, http=http, sleep=sleeps.append)

    assert sleeps == [3, 10]


def test_pauses_between_downloaded_products_only(tmp_path):
    replies = {"rows": [rows_reply(1), rows_reply(2)], "https://img/1": [png(5, 5), png(5, 5)]}
    sleeps: list[float] = []

    source.fetch_all([1, 2], tmp_path, http=FakeHttp(replies), sleep=sleeps.append)

    assert sleeps == [source.PAUSE_BETWEEN_PRODUCTS]


def test_missing_row_names_the_row(tmp_path):
    http = FakeHttp({"rows": [json.dumps({"rows": []}).encode()]})

    with pytest.raises(source.SourceError, match="row 42"):
        source.fetch_all([42], tmp_path, http=http, sleep=lambda s: None)


def test_missing_image_names_the_row(tmp_path):
    http = FakeHttp({"rows": [rows_reply(5, image=None)]})

    with pytest.raises(source.SourceError, match="row 5: product has no image"):
        source.fetch_all([5], tmp_path, http=http, sleep=lambda s: None)
