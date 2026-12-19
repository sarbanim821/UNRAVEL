import builtins

import pytest
from fastapi.testclient import TestClient

import flowchart
from flowchart import CodeSyntaxError, CodeTooLarge, FlowchartTooComplex, python_to_mermaid
from main import MAX_BODY_BYTES, app
from mermaid_helpers import chart, parse

client = TestClient(app)


# --------------------------------------------------------------------------- #
# Converter
# --------------------------------------------------------------------------- #
def test_empty_code_is_start_to_end():
    _, edges = chart("")
    assert edges == {("Start", None, "End")}


def test_sequential_statements_are_merged_into_one_block():
    _, edges = chart("x = 1\ny = x + 2\nprint(y)")
    assert ("Start", None, "x = 1\ny = x + 2\nprint(y)") in edges
    assert ("x = 1\ny = x + 2\nprint(y)", None, "End") in edges


def test_function_gets_its_own_subgraph():
    code = "def add(a, b=2):\n    total = a + b\n    return total\n"
    mermaid = python_to_mermaid(code)
    assert 'subgraph fn1["def add(a, b=2)"]' in mermaid
    _, edges = parse(mermaid)
    assert ("Start", None, "def add(a, b=2)") in edges  # definition in main flow
    assert ("def add(a, b=2)", None, "total = a + b") in edges
    assert ("total = a + b", None, "return total") in edges
    assert ("return total", None, "end add") in edges


def test_async_nested_functions_and_methods():
    code = (
        "class Greeter:\n"
        "    def hello(self):\n"
        "        async def inner():\n"
        "            pass\n"
        "        return inner\n"
    )
    labels, _ = chart(code)
    values = set(labels.values())
    assert "class Greeter" in values
    assert "def Greeter.hello(self)" in values
    assert "async def Greeter.hello.inner()" in values
    assert "end Greeter.hello.inner" in values


def test_if_else():
    _, edges = chart("if x > 0:\n    a()\nelse:\n    b()\nc()")
    assert ("if x > 0", "True", "a()") in edges
    assert ("if x > 0", "False", "b()") in edges
    assert ("a()", None, "c()") in edges
    assert ("b()", None, "c()") in edges


def test_if_without_else_falls_through():
    _, edges = chart("if ok:\n    a()\nb()")
    assert ("if ok", "False", "b()") in edges
    assert ("a()", None, "b()") in edges


def test_elif_chain():
    _, edges = chart("if a:\n    x()\nelif b:\n    y()\nelse:\n    z()")
    assert ("if a", "False", "if b") in edges
    assert ("if b", "True", "y()") in edges
    assert ("if b", "False", "z()") in edges


def test_for_loop_with_back_edge():
    _, edges = chart("for i in range(3):\n    print(i)\ndone()")
    assert ("for i in range(3)", "next item", "print(i)") in edges
    assert ("print(i)", None, "for i in range(3)") in edges  # loops back
    assert ("for i in range(3)", "done", "done()") in edges


def test_while_with_break_continue_and_else():
    code = (
        "while n > 0:\n"
        "    if n == 5:\n"
        "        break\n"
        "    if n % 2:\n"
        "        continue\n"
        "    n -= 1\n"
        "else:\n"
        "    finished()\n"
        "after()\n"
    )
    _, edges = chart(code)
    assert ("while n > 0", "True", "if n == 5") in edges
    assert ("continue", None, "while n > 0") in edges
    assert ("n -= 1", None, "while n > 0") in edges
    assert ("while n > 0", "False", "finished()") in edges  # else: only on normal exit
    assert ("break", None, "after()") in edges  # break skips the else block
    assert ("finished()", None, "after()") in edges


def test_return_inside_loop_goes_to_function_end():
    code = "def find(xs):\n    for x in xs:\n        if x:\n            return x\n    return None\n"
    _, edges = chart(code)
    assert ("return x", None, "end find") in edges
    assert ("return None", None, "end find") in edges


def test_try_except_finally_and_with_and_match():
    code = (
        "with open(p) as f:\n"
        "    try:\n"
        "        data = f.read()\n"
        "    except OSError as e:\n"
        "        raise ValueError(e)\n"
        "    finally:\n"
        "        log()\n"
        "match data:\n"
        "    case 'a':\n"
        "        a()\n"
        "    case _:\n"
        "        other()\n"
    )
    _, edges = chart(code)
    assert ("Start", None, "with open(p) as f") in edges
    assert ("try", "exception", "except OSError as e") in edges
    assert ("except OSError as e", None, "raise ValueError(e)") in edges
    # raising inside a handler still runs `finally` before leaving
    assert ("raise ValueError(e)", "raises", "finally (on raise)") in edges
    assert ("data = f.read()", None, "finally") in edges
    assert ("match data", "case 'a'", "a()") in edges
    assert ("match data", "case _", "other()") in edges
    assert not any(label == "no match" for _, label, _ in edges)  # `case _` is exhaustive


def test_special_characters_are_escaped():
    code = 's = "<b> & #1 `x`"'
    mermaid = python_to_mermaid(code)
    assert "<b>" not in mermaid and "`" not in mermaid
    labels, _ = parse(mermaid)
    assert "s = '<b> & #1 `x`'" in labels.values()


def test_long_labels_are_truncated():
    labels, _ = chart("x = " + " + ".join(["value"] * 50))
    assert all(len(text) <= flowchart.MAX_LABEL_CHARS for text in labels.values())


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
def test_syntax_error_reports_line_and_column():
    with pytest.raises(CodeSyntaxError) as info:
        python_to_mermaid("x = 1\ny = 2\nif x >:\n    pass\n")
    assert info.value.line == 3
    assert info.value.column is not None
    assert info.value.text == "if x >:"


def test_indentation_error_reports_line():
    with pytest.raises(CodeSyntaxError) as info:
        python_to_mermaid("def f():\nreturn 1\n")
    assert info.value.line == 2
    assert "indent" in info.value.message.lower()


def test_deeply_nested_code_is_rejected_cleanly():
    code = "".join("    " * i + "if x:\n" for i in range(150)) + "    " * 150 + "pass\n"
    with pytest.raises((FlowchartTooComplex, CodeSyntaxError)):
        python_to_mermaid(code)


def test_too_many_nodes_is_rejected(monkeypatch):
    monkeypatch.setattr(flowchart, "MAX_NODES", 10)
    with pytest.raises(FlowchartTooComplex):
        python_to_mermaid("\n".join(f"if x{i}:\n    pass" for i in range(20)))


def test_python_to_mermaid_rejects_oversized_code():
    big = "x = 1\n" * 20_000  # > 100k chars
    with pytest.raises(CodeTooLarge) as info:
        python_to_mermaid(big)
    assert info.value.length == len(big)
    assert info.value.limit == flowchart.MAX_CODE_CHARS


# --------------------------------------------------------------------------- #
# Safety: code must never run
# --------------------------------------------------------------------------- #
def test_code_is_never_executed(tmp_path, monkeypatch):
    marker = tmp_path / "pwned.txt"
    code = (
        "import os\n"
        f"open({str(marker)!r}, 'w').write('ran')\n"
        "os.system('echo pwned')\n"
        "raise SystemExit(1)\n"
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("user code must not be executed")

    monkeypatch.setattr(builtins, "exec", forbidden)
    monkeypatch.setattr(builtins, "eval", forbidden)

    response = client.post("/flowchart", json={"code": code})
    assert response.status_code == 200
    assert not marker.exists()


# --------------------------------------------------------------------------- #
# HTTP API
# --------------------------------------------------------------------------- #
def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_flowchart_endpoint_returns_mermaid():
    response = client.post("/flowchart", json={"code": "if a:\n    b()\n"})
    assert response.status_code == 200
    _, edges = parse(response.json()["mermaid"])
    assert ("if a", "True", "b()") in edges


def test_flowchart_endpoint_syntax_error():
    response = client.post("/flowchart", json={"code": "def f(:\n    pass\n"})
    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "syntax_error"
    assert body["line"] == 1
    assert isinstance(body["column"], int)
    assert body["message"]


def test_flowchart_endpoint_rejects_missing_or_oversized_code():
    assert client.post("/flowchart", json={}).status_code == 422
    big = "x = 1\n" * 20_000  # > 100k chars
    assert client.post("/flowchart", json={"code": big}).status_code == 422


def test_oversized_http_body_returns_413_with_cors_headers():
    huge = "x" * (MAX_BODY_BYTES + 1024)
    response = client.post(
        "/flowchart",
        json={"code": huge},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 413
    body = response.json()
    assert body["error"] == "payload_too_large"
    assert body["max_bytes"] == MAX_BODY_BYTES
    assert body["max_code_chars"] == flowchart.MAX_CODE_CHARS
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_flowchart_endpoint_too_complex(monkeypatch):
    monkeypatch.setattr(flowchart, "MAX_NODES", 5)
    response = client.post("/flowchart", json={"code": "\n".join(f"if x{i}: pass" for i in range(10))})
    assert response.status_code == 422
    assert response.json()["error"] == "too_complex"


def test_cors_allows_frontend_origin():
    response = client.options(
        "/flowchart",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
