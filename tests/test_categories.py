from pathlib import Path

from product_feed_gate import categories, sets

DATA = Path(__file__).parent.parent / "data"


def test_ancestors_go_from_root_to_leaf():
    assert categories.ancestors("A > B > C") == ["A", "A > B", "A > B > C"]


def test_tree_contains_every_ancestor_once():
    tree = categories.build_tree(["A > B > C", "A > B > D", "E"])
    assert tree == ["A", "A > B", "A > B > C", "A > B > D", "E"]


def test_shop_tree_is_closed_under_ancestors():
    tree = set(categories.load_tree(DATA / "categories.txt"))
    assert all(a in tree for c in tree for a in categories.ancestors(c))


def test_wrong_categories_of_the_demo_set_exist_in_the_tree():
    tree = set(categories.load_tree(DATA / "categories.txt"))
    targets = [e.value for e in sets.read(DATA / "demo.csv") if e.defect == "wrong_category"]
    assert targets
    assert all(t in tree for t in targets)
