"""The shop's category tree: categories of the evaluation set plus all their ancestors."""

from pathlib import Path

from product_feed_gate import sets, source

SEPARATOR = " > "
TREE = Path("data/categories.txt")


def ancestors(path: str) -> list[str]:
    parts = path.split(SEPARATOR)
    return [SEPARATOR.join(parts[:i]) for i in range(1, len(parts) + 1)]


def build_tree(paths: list[str]) -> list[str]:
    return sorted({a for p in paths for a in ancestors(p)})


def load_tree(tree: Path = TREE) -> list[str]:
    return [line for line in tree.read_text(encoding="utf-8").splitlines() if line]


def main() -> None:
    rows = sets.rows_needed(sets.read(sets.EVAL))
    products = source.fetch_all(rows, source.CACHE_DIR)
    tree = build_tree([p.category for p in products])
    TREE.write_text("\n".join(tree) + "\n", encoding="utf-8")
    print(f"{len(tree)} categories in {TREE}")


if __name__ == "__main__":
    main()
