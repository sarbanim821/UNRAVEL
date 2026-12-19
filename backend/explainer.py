"""Static AST-based plain-English explainer and metrics for Python code.

Safety: only inspects an already-parsed ``ast.Module`` (never compiles or runs code).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

_TRY_TYPES: tuple[type, ...] = tuple(
    t for t in (getattr(ast, "Try", None), getattr(ast, "TryStar", None)) if t
)
_NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Match,
    *_TRY_TYPES,
)


@dataclass
class CodeStats:
    lines: int
    functions: int
    classes: int
    loops: int
    branches: int
    try_blocks: int
    max_depth: int

    def to_dict(self) -> dict[str, int]:
        return {
            "lines": self.lines,
            "functions": self.functions,
            "classes": self.classes,
            "loops": self.loops,
            "branches": self.branches,
            "try_blocks": self.try_blocks,
            "max_depth": self.max_depth,
        }


def _short(text: str, limit: int = 44) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {word}"


def _max_nesting(stmts: list[ast.stmt], depth: int = 0) -> int:
    best = depth
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            best = max(best, _max_nesting(stmt.body, depth))
        elif isinstance(stmt, _NESTING_NODES):
            child_depth = depth + 1
            best = max(best, child_depth)
            for attr in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, attr, None)
                if isinstance(sub, list) and sub:
                    best = max(best, _max_nesting(sub, child_depth))
            if isinstance(stmt, _TRY_TYPES):
                for handler in stmt.handlers:
                    best = max(best, _max_nesting(handler.body, child_depth))
            elif isinstance(stmt, ast.Match):
                for case in stmt.cases:
                    best = max(best, _max_nesting(case.body, child_depth))
    return best


def _collect_stats(tree: ast.Module, source: str) -> CodeStats:
    lines = sum(1 for line in source.splitlines() if line.strip())
    functions = classes = loops = branches = try_blocks = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions += 1
        elif isinstance(node, ast.ClassDef):
            classes += 1
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            loops += 1
        elif isinstance(node, (ast.If, ast.Match)):
            branches += 1
        elif isinstance(node, _TRY_TYPES):
            try_blocks += 1

    return CodeStats(
        lines=lines,
        functions=functions,
        classes=classes,
        loops=loops,
        branches=branches,
        try_blocks=try_blocks,
        max_depth=_max_nesting(tree.body),
    )


def _describe_body_actions(stmts: list[ast.stmt], fn_name: str | None = None) -> list[str]:
    """Produce concise human-readable phrases for the key actions in a block."""
    loops: list[str] = []
    branches = 0
    catches: list[str] = []
    returns: list[str] = []
    calls: list[str] = []
    recursive = False
    has_break = False
    has_continue = False

    for stmt in stmts:
        for node in ast.walk(stmt):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not stmt:
                continue
            if isinstance(node, (ast.For, ast.AsyncFor)):
                target = _short(ast.unparse(node.iter), 24)
                loops.append(f"over {target}")
            elif isinstance(node, ast.While):
                cond = _short(ast.unparse(node.test), 24)
                loops.append(f"while {cond}")
            elif isinstance(node, (ast.If, ast.Match)):
                branches += 1
            elif isinstance(node, _TRY_TYPES):
                for handler in node.handlers:
                    if handler.type is not None:
                        catches.append(_short(ast.unparse(handler.type), 24))
                    else:
                        catches.append("any exception")
            elif isinstance(node, ast.Return):
                returns.append(_short(ast.unparse(node.value), 28) if node.value else "None")
            elif isinstance(node, ast.Break):
                has_break = True
            elif isinstance(node, ast.Continue):
                has_continue = True
            elif isinstance(node, ast.Call):
                callee = _short(ast.unparse(node.func), 24)
                if fn_name and callee == fn_name:
                    recursive = True
                elif callee not in calls:
                    calls.append(callee)

    parts: list[str] = []
    if recursive:
        parts.append("calls itself recursively")
    if loops:
        shown = ", ".join(dict.fromkeys(loops[:2]))
        extra = f" (+{len(loops) - 2} more)" if len(loops) > 2 else ""
        parts.append(f"loops {shown}{extra}")
    if branches:
        parts.append(f"checks {_plural(branches, 'condition')}")
    if has_continue and has_break:
        parts.append("uses break/continue")
    elif has_break:
        parts.append("exits early with break")
    elif has_continue:
        parts.append("skips iterations with continue")
    if catches:
        unique_catches = ", ".join(dict.fromkeys(catches[:3]))
        parts.append(f"handles {unique_catches}")
    if returns:
        unique_returns = ", ".join(dict.fromkeys(returns[:2]))
        parts.append(f"returns {unique_returns}")
    elif calls and not parts:
        parts.append(f"calls {', '.join(calls[:3])}")
    return parts


def _describe_function(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "Async function" if isinstance(fn, ast.AsyncFunctionDef) else "Function"
    sig = f"{fn.name}({ast.unparse(fn.args)})"
    actions = _describe_body_actions(fn.body, fn_name=fn.name)
    if not actions:
        return f"{prefix} {sig} executes a simple block."
    return f"{prefix} {sig} {', '.join(actions)}."


def _describe_class(cls: ast.ClassDef) -> str:
    methods = [item.name for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not methods:
        return f"Class {cls.name} with no methods."
    shown = ", ".join(methods[:4])
    more = f" (+{len(methods) - 4} more)" if len(methods) > 4 else ""
    return f"Class {cls.name} defining {_plural(len(methods), 'method')}: {shown}{more}."


def explain_module(tree: ast.Module, source: str) -> dict:
    """Return ``summary``, ``details``, and ``stats`` for a parsed Python module."""
    stats = _collect_stats(tree, source)

    if not tree.body:
        return {
            "summary": "Empty script — type or paste Python code on the left to visualize and explain it.",
            "details": [],
            "stats": stats.to_dict(),
        }

    top_defs: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    top_classes: list[ast.ClassDef] = []
    top_exec: list[ast.stmt] = []

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            top_defs.append(stmt)
        elif isinstance(stmt, ast.ClassDef):
            top_classes.append(stmt)
        else:
            top_exec.append(stmt)

    details: list[str] = []
    for cls in top_classes:
        details.append(_describe_class(cls))
    for fn in top_defs:
        details.append(_describe_function(fn))

    exec_actions = _describe_body_actions(top_exec)
    if top_exec:
        if exec_actions:
            details.append(f"Top-level flow {', '.join(exec_actions)}.")
        else:
            details.append(f"Top-level flow runs {_plural(len(top_exec), 'statement')}.")

    # Build a crisp 1–2 sentence executive summary.
    summary_parts: list[str] = []
    if top_classes:
        names = ", ".join(c.name for c in top_classes[:3])
        summary_parts.append(f"Defines {_plural(len(top_classes), 'class', 'classes')} ({names})")
    if top_defs:
        names = ", ".join(f"{fn.name}()" for fn in top_defs[:3])
        extra = f" and {len(top_defs) - 3} more" if len(top_defs) > 3 else ""
        summary_parts.append(f"Defines {_plural(len(top_defs), 'function')} ({names}{extra})")

    if top_exec:
        if exec_actions:
            lead = "Then " if summary_parts else "Runs top-level code that "
            summary_parts.append(f"{lead}{', '.join(exec_actions)}")
        elif not summary_parts:
            summary_parts.append(f"Runs {_plural(len(top_exec), 'top-level statement')}")

    summary = ". ".join(summary_parts) + "."
    return {
        "summary": summary,
        "details": details,
        "stats": stats.to_dict(),
    }
