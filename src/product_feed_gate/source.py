"""Dataset products, fetched one by one from the Hugging Face dataset viewer and cached."""

import argparse
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image

from product_feed_gate import sets

DATASET = "Shopify/product-catalogue"
SPLIT = "test"
ROWS_URL = "https://datasets-server.huggingface.co/rows"
IMAGE_MAX_SIDE = 512
PAUSE_BETWEEN_PRODUCTS = 1.0
MAX_TRIES = 8
CACHE_DIR = Path(".cache/source")

HttpGet = Callable[[str], bytes]


class SourceError(Exception):
    pass


@dataclass(frozen=True)
class SourceProduct:
    row: int
    title: str
    description: str
    brand: str
    category: str
    image: Path


def urllib_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def get_with_retry(url: str, http: HttpGet, sleep: Callable[[float], None]) -> bytes:
    for attempt in range(MAX_TRIES):
        try:
            return http(url)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == MAX_TRIES - 1:
                raise
            retry_after = (error.headers or {}).get("Retry-After")
            sleep(min(int(retry_after) if retry_after else 5 * (attempt + 1), 60))
    raise AssertionError("unreachable")


def rows_url(row: int) -> str:
    query = urllib.parse.urlencode(
        {"dataset": DATASET, "config": "default", "split": SPLIT, "offset": row, "length": 1}
    )
    return f"{ROWS_URL}?{query}"


def _paths(cache_dir: Path, row: int) -> tuple[Path, Path]:
    return cache_dir / f"{row}.json", cache_dir / f"{row}.jpg"


def load_cached(cache_dir: Path, row: int) -> SourceProduct | None:
    meta, image = _paths(cache_dir, row)
    if not (meta.exists() and image.exists()):
        return None
    fields = json.loads(meta.read_text(encoding="utf-8"))
    return SourceProduct(row=row, image=image, **fields)


def download(
    row: int, cache_dir: Path, http: HttpGet, sleep: Callable[[float], None]
) -> SourceProduct:
    reply = json.loads(get_with_retry(rows_url(row), http, sleep))
    rows = reply.get("rows") or []
    if not rows:
        raise SourceError(f"row {row}: not found in {DATASET} ({SPLIT})")
    data = rows[0]["row"]
    src = (data.get("product_image") or {}).get("src")
    if not src:
        raise SourceError(f"row {row}: product has no image")
    try:
        picture = Image.open(io.BytesIO(get_with_retry(src, http, sleep))).convert("RGB")
    except (urllib.error.HTTPError, OSError) as error:
        raise SourceError(f"row {row}: image cannot be downloaded or read: {error}") from error
    picture.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))

    cache_dir.mkdir(parents=True, exist_ok=True)
    meta, image = _paths(cache_dir, row)
    picture.save(image, "JPEG", quality=85)
    product = SourceProduct(
        row=row,
        title=data.get("product_title") or "",
        description=data.get("product_description") or "",
        brand=data.get("ground_truth_brand") or "",
        category=data.get("ground_truth_category") or "",
        image=image,
    )
    fields = {k: v for k, v in asdict(product).items() if k not in ("row", "image")}
    meta.write_text(json.dumps(fields, ensure_ascii=False, indent=1), encoding="utf-8")
    return product


def fetch_all(
    rows: list[int],
    cache_dir: Path,
    http: HttpGet = urllib_get,
    sleep: Callable[[float], None] = time.sleep,
) -> list[SourceProduct]:
    products, downloaded = [], 0
    for row in rows:
        cached = load_cached(cache_dir, row)
        if cached:
            products.append(cached)
            continue
        if downloaded:
            sleep(PAUSE_BETWEEN_PRODUCTS)
        products.append(download(row, cache_dir, http, sleep))
        downloaded += 1
    return products


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("set", type=Path, help="test set CSV")
    args = parser.parse_args(argv)
    products = fetch_all(sets.rows_needed(sets.read(args.set)), CACHE_DIR)
    print(f"{len(products)} products of {args.set} in {CACHE_DIR}")


if __name__ == "__main__":
    main()
