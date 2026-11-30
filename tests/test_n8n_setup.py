import urllib.error

import pytest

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


def test_shop_data_is_rebuilt_and_state_is_kept(monkeypatch, tmp_path):
    n8n = FakeN8n(existing=list(n8n_setup.TABLES))
    monkeypatch.setattr(n8n_setup, "N8n", lambda url: n8n)
    monkeypatch.setattr(n8n_setup, "CATEGORIES", tmp_path / "categories.txt")
    monkeypatch.setattr(n8n_setup, "PARTNERS", tmp_path / "partners.csv")
    (tmp_path / "categories.txt").write_text("A\nA > B\n")
    (tmp_path / "partners.csv").write_text(
        "partner_id,name,email,manager_email\nP1,Partner,p1@example.com,m@example.com\n"
    )
    monkeypatch.setenv("N8N_OWNER_EMAIL", "owner@example.com")
    monkeypatch.setenv("N8N_OWNER_PASSWORD", "secret")
    n8n_setup.main([])
    deleted = [path for method, path, _ in n8n.calls if method == "DELETE"]
    assert deleted == [
        "/rest/projects/p/data-tables/id-categories",
        "/rest/projects/p/data-tables/id-partners",
    ]
    inserts = [body["data"] for method, path, body in n8n.calls if path.endswith("/insert")]
    partner = {
        "partner_id": "P1",
        "name": "Partner",
        "email": "p1@example.com",
        "manager_email": "m@example.com",
    }
    assert inserts == [[{"path": "A"}, {"path": "A > B"}], [partner]]


class BusyN8n:
    """Refuses the first sign-ins with 429, as n8n does after too many attempts."""

    def __init__(self, refusals: int):
        self.refusals = refusals

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        if path == "/rest/login" and self.refusals:
            self.refusals -= 1
            raise urllib.error.HTTPError(path, 429, "Too Many Requests", None, None)
        return {"id": "p"}


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setenv("N8N_OWNER_EMAIL", "owner@example.com")
    monkeypatch.setenv("N8N_OWNER_PASSWORD", "secret")


def test_sign_in_waits_while_n8n_limits_attempts(monkeypatch, owner):
    monkeypatch.setattr(n8n_setup, "N8n", lambda url: BusyN8n(refusals=2))
    waits = []
    _, project_id = n8n_setup.connect(wait=waits.append)
    assert (project_id, waits) == ("p", [10, 10])


def test_sign_in_gives_up_after_the_last_try(monkeypatch, owner):
    monkeypatch.setattr(n8n_setup, "N8n", lambda url: BusyN8n(refusals=99))
    with pytest.raises(urllib.error.HTTPError):
        n8n_setup.connect(wait=lambda seconds: None)


class PagedN8n:
    """Gives rows 250 at a time, as n8n does whatever is asked for."""

    def __init__(self, count: int):
        self.count = count

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        if path.endswith("/data-tables"):
            return {"data": [{"name": "model_calls", "id": "t"}]}
        skip = int(path.split("skip=")[1])
        page = [{"id": i} for i in range(skip, min(skip + 250, self.count))]
        return {"count": self.count, "data": page}


@pytest.mark.parametrize("count", [0, 250, 253, 501])
def test_every_row_is_read_page_by_page(count):
    read = n8n_setup.rows(PagedN8n(count), "p", "model_calls")
    assert [r["id"] for r in read] == list(range(count))
