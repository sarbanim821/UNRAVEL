"""Tests for break, continue, return and try/except in the flowchart converter."""

import pytest
from fastapi.testclient import TestClient

from flowchart import CodeSyntaxError, python_to_mermaid
from main import app
from mermaid_helpers import EDGE_RE, NODE_RE, chart

client = TestClient(app)


def count(labels: dict, text: str) -> int:
    return sum(1 for value in labels.values() if value == text)


# --------------------------------------------------------------------------- #
# break
# --------------------------------------------------------------------------- #
def test_break_exits_loop_and_skips_else():
    code = (
        "for x in xs:\n"
        "    if x:\n"
        "        break\n"
        "    work(x)\n"
        "else:\n"
        "    nothing_found()\n"
        "after()\n"
    )
    _, edges = chart(code)
    assert ("if x", "True", "break") in edges
    assert ("break", None, "after()") in edges
    assert ("break", None, "nothing_found()") not in edges  # else is skipped
    assert ("for x in xs", "done", "nothing_found()") in edges
    assert ("work(x)", None, "for x in xs") in edges


def test_break_only_exits_innermost_loop():
    code = (
        "for row in rows:\n"
        "    for cell in row:\n"
        "        if cell:\n"
        "            break\n"
        "    next_row()\n"
    )
    _, edges = chart(code)
    assert ("break", None, "next_row()") in edges
    assert ("for cell in row", "done", "next_row()") in edges
    assert ("next_row()", None, "for row in rows") in edges


def test_break_out_of_while_true():
    code = (
        "while True:\n"
        "    line = read()\n"
        "    if not line:\n"
        "        break\n"
        "    handle(line)\n"
        "done()\n"
    )
    _, edges = chart(code)
    assert ("break", None, "done()") in edges
    assert ("handle(line)", None, "while True") in edges


def test_break_runs_finally_first():
    code = (
        "for job in jobs:\n"
        "    try:\n"
        "        if job.stop:\n"
        "            break\n"
        "        run(job)\n"
        "    finally:\n"
        "        cleanup()\n"
        "report()\n"
    )
    _, edges = chart(code)
    assert ("break", None, "finally (on break)") in edges
    assert ("break", None, "report()") not in edges
    assert ("finally (on break)", None, "cleanup()") in edges
    assert ("cleanup()", None, "report()") in edges  # the break copy leaves the loop
    assert ("run(job)", None, "finally") in edges  # normal path
    assert ("cleanup()", None, "for job in jobs") in edges  # normal path loops again


# --------------------------------------------------------------------------- #
# continue
# --------------------------------------------------------------------------- #
def test_continue_goes_to_innermost_loop_header():
    code = (
        "for a in xs:\n"
        "    for b in ys:\n"
        "        if b:\n"
        "            continue\n"
        "        use(b)\n"
    )
    _, edges = chart(code)
    assert ("continue", None, "for b in ys") in edges
    assert ("continue", None, "for a in xs") not in edges
    assert ("use(b)", None, "for b in ys") in edges


def test_continue_in_while_loop():
    code = "while n:\n    n -= 1\n    if n % 2:\n        continue\n    even(n)\n"
    _, edges = chart(code)
    assert ("if n % 2", "True", "continue") in edges
    assert ("continue", None, "while n") in edges


def test_continue_runs_finally_first():
    code = (
        "for job in jobs:\n"
        "    try:\n"
        "        if job.skip:\n"
        "            continue\n"
        "        run(job)\n"
        "    finally:\n"
        "        cleanup()\n"
    )
    _, edges = chart(code)
    assert ("continue", None, "finally (on continue)") in edges
    assert ("continue", None, "for job in jobs") not in edges
    assert ("cleanup()", None, "for job in jobs") in edges


# --------------------------------------------------------------------------- #
# return
# --------------------------------------------------------------------------- #
def test_early_return_skips_rest_of_function():
    code = (
        "def check(x):\n"
        "    if x < 0:\n"
        "        return 'negative'\n"
        "    total = x * 2\n"
        "    return total\n"
    )
    _, edges = chart(code)
    assert ("if x < 0", "True", "return 'negative'") in edges
    assert ("return 'negative'", None, "end check") in edges
    assert ("return 'negative'", None, "total = x * 2") not in edges
    assert ("if x < 0", "False", "total = x * 2") in edges
    assert ("return total", None, "end check") in edges


def test_bare_return_inside_loop_leaves_function():
    code = "def first(xs):\n    for x in xs:\n        if x:\n            return\n    log()\n"
    _, edges = chart(code)
    assert ("return", None, "end first") in edges
    assert ("for x in xs", "done", "log()") in edges


def test_return_runs_finally_and_paths_share_one_copy():
    code = (
        "def load(path):\n"
        "    f = open(path)\n"
        "    try:\n"
        "        if not f:\n"
        "            return None\n"
        "        return f.read()\n"
        "    finally:\n"
        "        f.close()\n"
    )
    labels, edges = chart(code)
    assert ("return None", None, "finally (on return)") in edges
    assert ("return f.read()", None, "finally (on return)") in edges
    assert ("finally (on return)", None, "f.close()") in edges
    assert ("f.close()", None, "end load") in edges
    assert count(labels, "finally (on return)") == 1
    assert count(labels, "finally") == 0  # every path returns, so no fall-through finally


def test_return_runs_nested_finally_blocks_inner_then_outer():
    code = (
        "def f():\n"
        "    try:\n"
        "        try:\n"
        "            return 1\n"
        "        finally:\n"
        "            inner()\n"
        "    finally:\n"
        "        outer()\n"
    )
    labels, edges = chart(code)
    assert ("return 1", None, "finally (on return)") in edges
    assert ("inner()", None, "finally (on return)") in edges
    assert ("outer()", None, "end f") in edges
    assert count(labels, "finally (on return)") == 2


def test_return_in_handler_runs_finally():
    code = (
        "def g():\n"
        "    try:\n"
        "        risky()\n"
        "    except ValueError:\n"
        "        return False\n"
        "    finally:\n"
        "        log()\n"
        "    return True\n"
    )
    _, edges = chart(code)
    assert ("except ValueError", None, "return False") in edges
    assert ("return False", None, "finally (on return)") in edges
    assert ("risky()", None, "finally") in edges
    assert ("log()", None, "return True") in edges
    assert ("log()", None, "end g") in edges


def test_return_inside_finally_overrides_earlier_return():
    code = "def h():\n    try:\n        return 1\n    finally:\n        return 2\n"
    _, edges = chart(code)
    assert ("return 1", None, "finally (on return)") in edges
    assert ("finally (on return)", None, "return 2") in edges
    assert ("return 2", None, "end h") in edges


# --------------------------------------------------------------------------- #
# try / except
# --------------------------------------------------------------------------- #
def test_each_handler_branches_from_try_and_rejoins():
    code = (
        "try:\n"
        "    risky()\n"
        "except ValueError as e:\n"
        "    bad(e)\n"
        "except (KeyError, IndexError):\n"
        "    missing()\n"
        "except:\n"
        "    other()\n"
        "after()\n"
    )
    _, edges = chart(code)
    for handler in ("except ValueError as e", "except (KeyError, IndexError)", "except"):
        assert ("try", "exception", handler) in edges
    for body in ("risky()", "bad(e)", "missing()", "other()"):
        assert (body, None, "after()") in edges


def test_try_else_runs_only_without_exception():
    code = (
        "try:\n"
        "    value = parse()\n"
        "except ValueError:\n"
        "    value = None\n"
        "else:\n"
        "    use(value)\n"
        "done()\n"
    )
    _, edges = chart(code)
    assert ("value = parse()", None, "use(value)") in edges
    assert ("use(value)", None, "done()") in edges
    assert ("value = None", None, "done()") in edges
    assert ("value = None", None, "use(value)") not in edges


def test_raise_in_try_body_goes_to_handlers():
    code = (
        "try:\n"
        "    if bad:\n"
        "        raise ValueError('bad')\n"
        "    ok()\n"
        "except ValueError:\n"
        "    recover()\n"
    )
    _, edges = chart(code)
    assert ("raise ValueError('bad')", "raises", "except ValueError") in edges
    assert ("raise ValueError('bad')", "raises", "End") not in edges


def test_raise_with_only_finally_runs_finally_then_leaves():
    code = "try:\n    raise RuntimeError\nfinally:\n    cleanup()\n"
    labels, edges = chart(code)
    assert ("raise RuntimeError", "raises", "finally (on raise)") in edges
    assert ("cleanup()", None, "End") in edges
    assert count(labels, "finally") == 0


def test_inner_raise_is_caught_by_inner_handler_only():
    code = (
        "try:\n"
        "    try:\n"
        "        raise A\n"
        "    except A:\n"
        "        inner_fix()\n"
        "except B:\n"
        "    outer_fix()\n"
    )
    _, edges = chart(code)
    assert ("raise A", "raises", "except A") in edges
    assert ("raise A", "raises", "except B") not in edges


def test_reraise_in_handler_is_not_caught_by_sibling_handler():
    code = (
        "def f():\n"
        "    try:\n"
        "        work()\n"
        "    except ValueError:\n"
        "        log()\n"
        "        raise\n"
        "    except KeyError:\n"
        "        pass\n"
    )
    _, edges = chart(code)
    assert ("log()", None, "raise") in edges
    assert ("raise", "raises", "end f") in edges
    assert ("raise", "raises", "except KeyError") not in edges


def test_except_star_label():
    code = "try:\n    run()\nexcept* ValueError as group:\n    handle(group)\n"
    _, edges = chart(code)
    assert ("try", "exception", "except* ValueError as group") in edges


# --------------------------------------------------------------------------- #
# Every jump node must lead somewhere (no dead ends in the chart)
# --------------------------------------------------------------------------- #
JUMP_PREFIXES = ("break", "continue", "return", "raise")
SNIPPETS = [
    "for x in xs:\n    try:\n        break\n    finally:\n        a()\n",
    "while x:\n    try:\n        continue\n    except E:\n        break\n    finally:\n        a()\n",
    "def f():\n    for x in xs:\n        try:\n            return x\n        except E:\n            raise\n        finally:\n            if x:\n                continue\n",
    "def g():\n    try:\n        try:\n            raise A\n        finally:\n            b()\n    except A:\n        return 1\n",
]


@pytest.mark.parametrize("code", SNIPPETS)
def test_every_jump_node_has_an_outgoing_edge(code):
    mermaid = python_to_mermaid(code)
    labels, sources = {}, set()
    for line in (line.strip() for line in mermaid.splitlines()):
        if m := NODE_RE.match(line):
            labels[m.group(1)] = m.group(3)
        elif m := EDGE_RE.match(line):
            sources.add(m.group(1))
    jumps = [node for node, text in labels.items() if text.startswith(JUMP_PREFIXES)]
    assert jumps
    for node in jumps:
        assert node in sources, f"jump {labels[node]!r} leads nowhere"


# --------------------------------------------------------------------------- #
# Misplaced jumps are syntax errors (ast.parse alone accepts them)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("code", "line", "column", "message"),
    [
        ("break", 1, 1, "'break' outside loop"),
        ("x = 1\ncontinue", 2, 1, "'continue' not properly in loop"),
        ("x = 1\nif x:\n    return x", 3, 5, "'return' outside function"),
        ("for x in xs:\n    def f():\n        break", 3, 9, "'break' outside loop"),
        ("def f():\n    class C:\n        return 1", 3, 9, "'return' outside function"),
        ("for x in xs:\n    pass\nelse:\n    break", 4, 5, "'break' outside loop"),
        (
            "try:\n    pass\nexcept:\n    pass\nexcept ValueError:\n    pass",
            3,
            1,
            "default 'except:' must be last",
        ),
    ],
)
def test_misplaced_jumps_are_syntax_errors(code, line, column, message):
    with pytest.raises(CodeSyntaxError) as info:
        python_to_mermaid(code)
    assert info.value.message == message
    assert info.value.line == line
    assert info.value.column == column
    # Same message and line CPython's compiler gives. compile() only builds
    # bytecode and is used here as a reference; the converter never calls it.
    with pytest.raises(SyntaxError) as reference:
        compile(code, "<input>", "exec")
    assert reference.value.msg == message
    assert reference.value.lineno == line


@pytest.mark.parametrize(
    "code",
    [
        "for a in x:\n    for b in y:\n        pass\n    else:\n        break\n",
        "for x in xs:\n    def f():\n        for y in ys:\n            break\n        return 1\n",
        "class C:\n    def m(self):\n        while True:\n            return self\n",
    ],
)
def test_correctly_placed_jumps_are_accepted(code):
    compile(code, "<input>", "exec")  # reference: CPython accepts these too
    chart(code)


def test_endpoint_reports_misplaced_break_with_line_number():
    response = client.post("/flowchart", json={"code": "for x in y:\n    pass\nbreak\n"})
    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "syntax_error"
    assert body["message"] == "'break' outside loop"
    assert body["line"] == 3
    assert body["column"] == 1
    assert body["text"] == "break"
