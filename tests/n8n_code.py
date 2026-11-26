"""Runs the JavaScript of an n8n Code node from a workflow file in node."""

import json
import subprocess
from pathlib import Path

WORKFLOWS = Path(__file__).parents[1] / "workflows"
EXECUTION_ID = "77"

# Stands in for the n8n Code node runtime. $(name) returns other nodes' items, $input this
# node's, this.helpers reads binary data of input items. A node that runs once for each item
# also gets $json and $(name).item: the item at the same position.
HARNESS = """
const { code, nodes, input, each, executionId } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const AsyncFunction = (async () => {}).constructor;
const $execution = { id: executionId };
const helpers = {
  getBinaryDataBuffer: async (i, name) => Buffer.from(input[i].binary[name].data, 'base64'),
};
const run = (index) => {
  const $ = (name) => {
    const items = nodes[name];
    return { all: () => items, first: () => items[0], item: items[index] };
  };
  const $input = { all: () => input, first: () => input[0], item: input[index] };
  return AsyncFunction('$', '$input', '$json', '$execution', code).call(
    { helpers }, $, $input, input[index]?.json, $execution,
  );
};
const result = each ? Promise.all(input.map((_, index) => run(index))) : run(0);
result.then((items) => process.stdout.write(JSON.stringify(items)));
"""


def run_node(workflow: str, name: str, nodes: dict, input_items: list) -> list:
    nodes_in_file = json.loads((WORKFLOWS / f"{workflow}.json").read_text())["nodes"]
    parameters = next(n for n in nodes_in_file if n["name"] == name)["parameters"]
    payload = {
        "code": parameters["jsCode"],
        "nodes": nodes,
        "input": input_items,
        "each": parameters.get("mode") == "runOnceForEachItem",
        "executionId": EXECUTION_ID,
    }
    result = subprocess.run(
        ["node", "-e", HARNESS],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)
