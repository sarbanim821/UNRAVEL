"""Tests for the brief code explainer, code stats, and node-to-line mapping."""

from fastapi.testclient import TestClient

from flowchart import python_to_flowchart_data
from main import app

client = TestClient(app)


def test_explainer_handles_empty_code():
    data = python_to_flowchart_data("")
    assert "Empty" in data["summary"]
    assert data["details"] == []
    assert data["stats"] == {
        "lines": 0,
        "functions": 0,
        "classes": 0,
        "loops": 0,
        "branches": 0,
        "try_blocks": 0,
        "max_depth": 0,
    }


def test_explainer_summarizes_functions_loops_branches_and_stats():
    code = (
        "def classify(numbers):\n"
        "    evens, odds = [], []\n"
        "    for n in numbers:\n"
        "        if n < 0:\n"
        "            continue\n"
        "        if n % 2 == 0:\n"
        "            evens.append(n)\n"
        "        else:\n"
        "            odds.append(n)\n"
        "    return evens, odds\n"
        "\n"
        "result = classify([1, 2, -3, 4])\n"
    )
    data = python_to_flowchart_data(code)
    assert "classify()" in data["summary"]
    assert any("classify(numbers)" in item and "loops over numbers" in item for item in data["details"])
    assert any("skips iterations with continue" in item for item in data["details"])
    assert data["stats"]["functions"] == 1
    assert data["stats"]["loops"] == 1
    assert data["stats"]["branches"] == 2
    assert data["stats"]["max_depth"] == 2


def test_explainer_detects_recursion_and_try_except():
    code = (
        "def factorial(n):\n"
        "    try:\n"
        "        if n <= 1:\n"
        "            return 1\n"
        "        return n * factorial(n - 1)\n"
        "    except RecursionError:\n"
        "        return 0\n"
    )
    data = python_to_flowchart_data(code)
    assert any("calls itself recursively" in item for item in data["details"])
    assert any("handles RecursionError" in item for item in data["details"])
    assert data["stats"]["try_blocks"] == 1


def test_node_lines_map_flowchart_nodes_to_source_lines():
    code = "x = 1\ny = 2\nif x > 0:\n    print(y)\n"
    response = client.post("/flowchart", json={"code": code})
    assert response.status_code == 200
    body = response.json()

    assert body["summary"]
    assert body["stats"]["branches"] == 1
    spans = list(body["node_lines"].values())
    # Merged simple block x=1 / y=2 spans lines 1..2, decision is line 3, print is line 4
    assert {"start_line": 1, "end_line": 2} in spans
    assert {"start_line": 3, "end_line": 3} in spans
    assert {"start_line": 4, "end_line": 4} in spans
