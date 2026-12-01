import json
from collections import Counter

import pytest
from n8n_code import WORKFLOWS

FILES = sorted(WORKFLOWS.glob("*.json"))


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_nodes_have_ids_and_names_of_their_own(file):
    # n8n refuses to import a workflow in which two nodes share an id.
    nodes = json.loads(file.read_text())["nodes"]
    for field in ("id", "name"):
        assert [v for v, n in Counter(node[field] for node in nodes).items() if n > 1] == []


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_connections_join_nodes_that_exist(file):
    workflow = json.loads(file.read_text())
    names = {node["name"] for node in workflow["nodes"]}
    ends = {
        end["node"]
        for outputs in workflow["connections"].values()
        for kind in outputs.values()
        for output in kind
        for end in output
    }
    assert set(workflow["connections"]) | ends <= names
