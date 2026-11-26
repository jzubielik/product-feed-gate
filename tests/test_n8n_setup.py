from product_feed_gate import n8n_setup


class FakeN8n:
    def __init__(self, existing: list[str]):
        self.tables = {name: f"id-{name}" for name in existing}
        self.calls = []

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        self.calls.append((method, path, body))
        if path == "/rest/login":
            return {}
        if path == "/rest/projects/personal":
            return {"id": "p"}
        if method == "GET":
            return {"data": [{"name": n, "id": i} for n, i in self.tables.items()]}
        if method == "POST" and path.endswith("/data-tables"):
            self.tables[body["name"]] = f"id-{body['name']}"
            return {"id": self.tables[body["name"]]}
        if method == "DELETE":
            self.tables = {n: i for n, i in self.tables.items() if not path.endswith(i)}
        return {}


def test_creates_only_missing_tables():
    n8n = FakeN8n(existing=["products"])
    created = n8n_setup.ensure_tables(n8n, "p")
    assert set(created) == set(n8n_setup.TABLES) - {"products"}


def test_categories_are_rebuilt_and_state_is_kept(monkeypatch, tmp_path):
    n8n = FakeN8n(existing=list(n8n_setup.TABLES))
    monkeypatch.setattr(n8n_setup, "N8n", lambda url: n8n)
    monkeypatch.setattr(n8n_setup, "CATEGORIES", tmp_path / "categories.txt")
    (tmp_path / "categories.txt").write_text("A\nA > B\n")
    monkeypatch.setenv("N8N_OWNER_EMAIL", "owner@example.com")
    monkeypatch.setenv("N8N_OWNER_PASSWORD", "secret")
    n8n_setup.main([])
    deleted = [path for method, path, _ in n8n.calls if method == "DELETE"]
    assert deleted == ["/rest/projects/p/data-tables/id-categories"]
    inserts = [body for method, path, body in n8n.calls if path.endswith("/insert")]
    assert inserts == [{"data": [{"path": "A"}, {"path": "A > B"}], "returnType": "count"}]
