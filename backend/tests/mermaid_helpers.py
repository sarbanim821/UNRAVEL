"""Helpers that parse our Mermaid output back into a small graph for assertions."""

import re

import pytest

from flowchart import python_to_mermaid

NODE_RE = re.compile(r'^(n\d+)(\(\[|\{\{|\[|\{|\()"(.*)"(\]\)|\}\}|\]|\}|\))$')
EDGE_RE = re.compile(r'^(n\d+) -->(?:\|"(.*)"\|)? (n\d+)$')
UNESCAPE = [("#quot;", '"'), ("#lt;", "<"), ("#gt;", ">"), ("#38;", "&"), ("#96;", "`"), ("#35;", "#")]


def unescape(text: str) -> str:
    text = text.replace("<br/>", "\n")
    for entity, char in UNESCAPE:
        text = text.replace(entity, char)
    return text


def parse(mermaid: str):
    """Validate structure and return (labels by id, edges as label triples)."""
    lines = [line.strip() for line in mermaid.strip().splitlines()]
    assert lines[0] == "flowchart TD"
    labels, raw_edges, depth = {}, [], 0
    for line in lines[1:]:
        if m := NODE_RE.match(line):
            assert m.group(1) not in labels, f"duplicate node {m.group(1)}"
            assert '"' not in m.group(3), f"unescaped quote in {line!r}"
            labels[m.group(1)] = unescape(m.group(3))
        elif m := EDGE_RE.match(line):
            raw_edges.append((m.group(1), m.group(2), m.group(3)))
        elif line.startswith("subgraph "):
            depth += 1
        elif line == "end":
            depth -= 1
        elif line == "direction TB":
            pass
        elif line.startswith(("classDef ", "class ")):
            pass
        else:
            pytest.fail(f"unrecognised Mermaid line: {line!r}")
    assert depth == 0, "unbalanced subgraph/end"
    for src, _, dst in raw_edges:
        assert src in labels and dst in labels, f"edge to undeclared node: {src}->{dst}"
    edges = {(labels[s], unescape(l) if l else None, labels[d]) for s, l, d in raw_edges}
    return labels, edges


def chart(code: str):
    return parse(python_to_mermaid(code))
