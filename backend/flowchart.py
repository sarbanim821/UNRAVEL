"""Convert Python source code into a Mermaid flowchart.

Safety: the source is only *parsed* with ``ast.parse``. It is never compiled to
bytecode, imported, or executed, so arbitrary user code cannot run here.
"""

from __future__ import annotations

import ast
import warnings
from collections import deque
from dataclasses import dataclass, field

from explainer import explain_module

MAX_CODE_CHARS = 100_000
MAX_LABEL_CHARS = 60
MAX_LINES_PER_BLOCK = 6
MAX_NODES = 2000

# (source node id, optional edge label) – edges still waiting for a target.
Pending = list[tuple[str, str | None]]

_TRY_TYPES: tuple[type, ...] = tuple(
    t for t in (getattr(ast, "Try", None), getattr(ast, "TryStar", None)) if t
)
_CONTROL_FLOW = (
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
    ast.Match, ast.Return, ast.Raise, ast.Break, ast.Continue, *_TRY_TYPES,
)


class FlowchartError(Exception):
    """Base class for errors raised while building a flowchart."""


class CodeSyntaxError(FlowchartError):
    """The submitted code is not valid Python."""

    def __init__(self, exc: SyntaxError):
        super().__init__(exc.msg)
        self.message = exc.msg
        self.line = exc.lineno
        self.column = exc.offset
        self.end_line = getattr(exc, "end_lineno", None)
        self.end_column = getattr(exc, "end_offset", None)
        self.text = exc.text.rstrip("\r\n") if exc.text else None

    def to_dict(self) -> dict:
        return {
            "message": self.message,
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "end_column": self.end_column,
            "text": self.text,
        }


class FlowchartTooComplex(FlowchartError):
    """The code is too large or too deeply nested to chart."""


class CodeTooLarge(FlowchartTooComplex):
    """The submitted source code exceeds ``MAX_CODE_CHARS``."""

    def __init__(self, length: int, limit: int = MAX_CODE_CHARS):
        super().__init__(f"Code is too large ({length:,} characters; maximum is {limit:,}).")
        self.length = length
        self.limit = limit


# --------------------------------------------------------------------------- #
# Label helpers
# --------------------------------------------------------------------------- #
def _escape(text: str) -> str:
    """Escape text for use inside a quoted Mermaid label."""
    return (
        text.replace("#", "#35;")  # must be first: entities below start with '#'
        .replace("&", "#38;")
        .replace('"', "#quot;")
        .replace("<", "#lt;")
        .replace(">", "#gt;")
        .replace("`", "#96;")
    )


def _short(text: str) -> str:
    text = " ".join(text.split())  # collapse newlines / runs of whitespace
    if len(text) > MAX_LABEL_CHARS:
        text = text[: MAX_LABEL_CHARS - 1] + "…"
    return text


def _src(node: ast.AST) -> str:
    return _short(ast.unparse(node))


def _signature(fn: ast.FunctionDef | ast.AsyncFunctionDef, qualname: str) -> str:
    prefix = "async def" if isinstance(fn, ast.AsyncFunctionDef) else "def"
    return _short(f"{prefix} {qualname}({ast.unparse(fn.args)})")


# --------------------------------------------------------------------------- #
# Graph builder
# --------------------------------------------------------------------------- #
_SHAPES = {
    "terminal": ('(["', '"])'),
    "process": ('["', '"]'),
    "decision": ('{"', '"}'),
    "loop": ('{{"', '"}}'),
    "jump": ('("', '")'),
    "handler": ('["', '"]'),
}

_CLASS_STYLES = {
    "terminal": "fill:#18332f,stroke:#9fb174,stroke-width:2px,color:#f0ebe3",
    "process": "fill:#2c5234,stroke:#88b04b,stroke-width:2px,color:#f4f1ea",
    "decision": "fill:#546223,stroke:#c4ba78,stroke-width:2px,color:#faf6ec",
    "loop": "fill:#6a5344,stroke:#c7a892,stroke-width:2px,color:#faf4ee",
    "jump": "fill:#77202f,stroke:#d96b6b,stroke-width:2px,color:#fdeceb",
    "handler": "fill:#7f3b2b,stroke:#d67d64,stroke-width:2px,color:#fdf0ec",
}


@dataclass
class _Loop:
    """An enclosing loop: `continue` targets `header`, `break` exits collect in `breaks`."""

    header: str
    breaks: Pending = field(default_factory=list)


@dataclass
class _TryFrame:
    """An enclosing try statement.

    While the try *body* is being built (`catching` is True) a `raise` goes to the
    except handlers. Any jump that leaves the statement (return / break /
    continue / uncaught raise) first runs a copy of the `finally` block.
    """

    handlers: list[str]
    finalbody: list[ast.stmt]
    catching: bool = True
    finally_copies: dict[str, str] = field(default_factory=dict)  # jump kind -> entry node


@dataclass
class _Scope:
    end: str
    lines: list[str]
    stack: list[_Loop | _TryFrame] = field(default_factory=list)  # innermost last


class _Builder:
    def __init__(self) -> None:
        self._count = 0
        self._defs: deque[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = deque()
        self._classes: dict[str, list[str]] = {name: [] for name in _CLASS_STYLES}
        self.node_lines: dict[str, dict[str, int]] = {}

    # -- primitives --------------------------------------------------------- #
    def _new_id(self) -> str:
        self._count += 1
        if self._count > MAX_NODES:
            raise FlowchartTooComplex(f"Flowchart would exceed {MAX_NODES} nodes.")
        return f"n{self._count}"

    def _record_lines(self, node_id: str, lines: tuple[int, int] | None) -> None:
        if lines is not None:
            start, end = lines
            self.node_lines[node_id] = {"start_line": start, "end_line": max(start, end)}

    @staticmethod
    def _span(node: ast.AST) -> tuple[int, int] | None:
        lineno = getattr(node, "lineno", None)
        if lineno is None:
            return None
        end = getattr(node, "end_lineno", None) or lineno
        return (lineno, end)

    def _declare(
        self,
        lines: list[str],
        node_id: str,
        label: str,
        shape: str,
        source_lines: tuple[int, int] | None = None,
    ) -> None:
        left, right = _SHAPES[shape]
        text = "<br/>".join(_escape(part) for part in label.split("\n"))
        lines.append(f"{node_id}{left}{text}{right}")
        self._classes[shape].append(node_id)
        self._record_lines(node_id, source_lines)

    def _node(
        self,
        scope: _Scope,
        label: str,
        shape: str,
        source_lines: tuple[int, int] | None = None,
    ) -> str:
        node_id = self._new_id()
        self._declare(scope.lines, node_id, label, shape, source_lines)
        return node_id

    @staticmethod
    def _connect(scope: _Scope, pending: Pending, target: str) -> None:
        for source, label in pending:
            if label:
                scope.lines.append(f'{source} -->|"{_escape(label)}"| {target}')
            else:
                scope.lines.append(f"{source} --> {target}")

    def _step(
        self,
        scope: _Scope,
        pending: Pending,
        label: str,
        shape: str,
        source_lines: tuple[int, int] | None = None,
    ) -> str:
        node_id = self._node(scope, label, shape, source_lines)
        self._connect(scope, pending, node_id)
        return node_id

    # -- entry point -------------------------------------------------------- #
    def build(self, tree: ast.Module) -> str:
        out = ["flowchart TD"]

        main = _Scope(end=self._new_id(), lines=[])
        start = self._node(main, "Start", "terminal")
        exits = self._block(tree.body, [(start, None)], main, prefix="")
        self._connect(main, exits, main.end)
        self._declare(main.lines, main.end, "End", "terminal")
        out += [f"    {line}" for line in main.lines]

        subgraph = 0
        while self._defs:
            qualname, fn = self._defs.popleft()
            subgraph += 1
            title = _signature(fn, qualname)
            scope = _Scope(end=self._new_id(), lines=[])
            begin = self._node(scope, title, "terminal", (fn.lineno, fn.lineno))
            exits = self._block(fn.body, [(begin, None)], scope, prefix=f"{qualname}.")
            self._connect(scope, exits, scope.end)
            self._declare(scope.lines, scope.end, f"end {qualname}", "terminal")

            out.append(f'    subgraph fn{subgraph}["{_escape(title)}"]')
            out.append("        direction TB")
            out += [f"        {line}" for line in scope.lines]
            out.append("    end")

        for name, node_ids in self._classes.items():
            if node_ids:
                out.append(f"    classDef {name} {_CLASS_STYLES[name]}")
                out.append(f"    class {','.join(node_ids)} {name}")

        return "\n".join(out) + "\n"

    # -- statement sequences ------------------------------------------------ #
    def _block(self, stmts: list[ast.stmt], pending: Pending, scope: _Scope, prefix: str) -> Pending:
        buffer: list[str] = []
        buf_start: int | None = None
        buf_end: int | None = None

        def flush() -> None:
            nonlocal pending, buf_start, buf_end
            if buffer:
                span = (buf_start, buf_end) if buf_start is not None and buf_end is not None else None
                node_id = self._step(scope, pending, "\n".join(buffer), "process", span)
                pending = [(node_id, None)]
                buffer.clear()
                buf_start = None
                buf_end = None

        for stmt in stmts:
            if isinstance(stmt, _CONTROL_FLOW):
                flush()
                pending = self._compound(stmt, pending, scope, prefix)
            else:
                buffer.append(self._simple_label(stmt, prefix))
                span = self._span(stmt)
                if span is not None:
                    buf_start = span[0] if buf_start is None else min(buf_start, span[0])
                    buf_end = span[1] if buf_end is None else max(buf_end, span[1])
                if len(buffer) >= MAX_LINES_PER_BLOCK:
                    flush()
        flush()
        return pending

    def _simple_label(self, stmt: ast.stmt, prefix: str) -> str:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = prefix + stmt.name
            self._defs.append((qualname, stmt))
            return _signature(stmt, qualname)
        if isinstance(stmt, ast.ClassDef):
            self._queue_methods(stmt, prefix + stmt.name)
            return _short(f"class {stmt.name}")
        return _src(stmt)

    def _queue_methods(self, cls: ast.ClassDef, qualname: str) -> None:
        for item in cls.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._defs.append((f"{qualname}.{item.name}", item))
            elif isinstance(item, ast.ClassDef):
                self._queue_methods(item, f"{qualname}.{item.name}")

    # -- control flow ------------------------------------------------------- #
    def _compound(self, stmt: ast.stmt, pending: Pending, scope: _Scope, prefix: str) -> Pending:
        if isinstance(stmt, ast.If):
            decision = self._step(scope, pending, f"if {_src(stmt.test)}", "decision", (stmt.lineno, stmt.lineno))
            exits = self._block(stmt.body, [(decision, "True")], scope, prefix)
            if stmt.orelse:
                exits += self._block(stmt.orelse, [(decision, "False")], scope, prefix)
            else:
                exits.append((decision, "False"))
            return exits

        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            kw = "async for" if isinstance(stmt, ast.AsyncFor) else "for"
            label = _short(f"{kw} {ast.unparse(stmt.target)} in {ast.unparse(stmt.iter)}")
            return self._loop(stmt, label, "next item", "done", pending, scope, prefix)

        if isinstance(stmt, ast.While):
            return self._loop(stmt, f"while {_src(stmt.test)}", "True", "False", pending, scope, prefix)

        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            kw = "async with" if isinstance(stmt, ast.AsyncWith) else "with"
            items = ", ".join(ast.unparse(item) for item in stmt.items)
            node_id = self._step(scope, pending, _short(f"{kw} {items}"), "process", (stmt.lineno, stmt.lineno))
            return self._block(stmt.body, [(node_id, None)], scope, prefix)

        if isinstance(stmt, _TRY_TYPES):
            return self._try(stmt, pending, scope, prefix)

        if isinstance(stmt, ast.Match):
            return self._match(stmt, pending, scope, prefix)

        if isinstance(stmt, ast.Return):
            label = f"return {_src(stmt.value)}" if stmt.value else "return"
            node_id = self._step(scope, pending, _short(label), "jump", self._span(stmt))
            self._route(scope, [(node_id, None)], "return", prefix)
            return []

        if isinstance(stmt, ast.Raise):
            label = f"raise {_src(stmt.exc)}" if stmt.exc else "raise"
            node_id = self._step(scope, pending, _short(label), "jump", self._span(stmt))
            self._route(scope, [(node_id, "raises")], "raise", prefix)
            return []

        if isinstance(stmt, (ast.Break, ast.Continue)):
            kind = "break" if isinstance(stmt, ast.Break) else "continue"
            node_id = self._step(scope, pending, kind, "jump", self._span(stmt))
            self._route(scope, [(node_id, None)], kind, prefix)
            return []

        raise AssertionError(f"unhandled statement {type(stmt).__name__}")  # pragma: no cover

    def _route(self, scope: _Scope, pending: Pending, kind: str, prefix: str) -> None:
        """Send a jump (`return`/`raise`/`break`/`continue`) to where it really goes.

        Walks outward through enclosing loops and try statements: a `break` or
        `continue` stops at the innermost loop, a `raise` inside a try body goes
        to its except handlers, and every `finally` crossed on the way runs first.
        """
        frames = scope.stack
        for depth in range(len(frames) - 1, -1, -1):
            frame = frames[depth]
            if isinstance(frame, _Loop):
                if kind == "break":
                    frame.breaks.extend(pending)
                    return
                if kind == "continue":
                    self._connect(scope, pending, frame.header)
                    return
                continue

            if kind == "raise" and frame.catching and frame.handlers:
                for handler in frame.handlers:
                    self._connect(scope, pending, handler)
                return

            if frame.finalbody:
                if kind in frame.finally_copies:  # this exit path is already drawn
                    self._connect(scope, pending, frame.finally_copies[kind])
                    return
                entry = self._step(scope, pending, f"finally (on {kind})", "process")
                frame.finally_copies[kind] = entry
                # Jumps inside the finally block only see the frames outside this try.
                scope.stack = frames[:depth]
                try:
                    pending = self._block(frame.finalbody, [(entry, None)], scope, prefix)
                finally:
                    scope.stack = frames
                if not pending:  # the finally block itself returned/raised/etc.
                    return

        # Reached the function (or module) level.
        if kind in ("return", "raise"):
            self._connect(scope, pending, scope.end)
        # A break/continue with no loop is rejected by _check_jumps before building.

    def _loop(self, stmt, label, enter_label, exit_label, pending, scope, prefix) -> Pending:
        header = self._step(scope, pending, label, "loop", (stmt.lineno, stmt.lineno))
        loop = _Loop(header)
        scope.stack.append(loop)
        try:
            body_exits = self._block(stmt.body, [(header, enter_label)], scope, prefix)
        finally:
            scope.stack.pop()
        self._connect(scope, body_exits, header)  # back edge

        exits: Pending = [(header, exit_label)]
        if stmt.orelse:  # runs only when the loop finishes without `break`
            exits = self._block(stmt.orelse, exits, scope, prefix)
        return exits + loop.breaks

    def _try(self, stmt, pending, scope, prefix) -> Pending:
        star = "*" if type(stmt).__name__ == "TryStar" else ""
        try_node = self._step(scope, pending, "try", "process", (stmt.lineno, stmt.lineno))

        # Handler nodes are created up front so a `raise` in the body can target them.
        handler_ids = []
        for handler in stmt.handlers:
            label = f"except{star}"
            if handler.type is not None:
                label += f" {ast.unparse(handler.type)}"
            if handler.name:
                label += f" as {handler.name}"
            handler_ids.append(
                self._step(scope, [(try_node, "exception")], _short(label), "handler", (handler.lineno, handler.lineno))
            )

        frame = _TryFrame(handlers=handler_ids, finalbody=stmt.finalbody)
        scope.stack.append(frame)
        try:
            exits = self._block(stmt.body, [(try_node, None)], scope, prefix)
            frame.catching = False  # raises in else/except blocks are not caught here
            if stmt.orelse:  # runs only when the body raised nothing
                exits = self._block(stmt.orelse, exits, scope, prefix)
            for handler_id, handler in zip(handler_ids, stmt.handlers):
                exits += self._block(handler.body, [(handler_id, None)], scope, prefix)
        finally:
            scope.stack.pop()

        if stmt.finalbody and exits:  # normal (fall-through) path into finally
            final = self._step(scope, exits, "finally", "process")
            exits = self._block(stmt.finalbody, [(final, None)], scope, prefix)
        return exits

    def _match(self, stmt: ast.Match, pending, scope, prefix) -> Pending:
        decision = self._step(scope, pending, f"match {_src(stmt.subject)}", "decision", (stmt.lineno, stmt.lineno))
        exits: Pending = []
        for case in stmt.cases:
            label = f"case {ast.unparse(case.pattern)}"
            if case.guard is not None:
                label += f" if {ast.unparse(case.guard)}"
            exits += self._block(case.body, [(decision, _short(label))], scope, prefix)
        last = stmt.cases[-1]
        wildcard = isinstance(last.pattern, ast.MatchAs) and last.pattern.pattern is None
        if not (wildcard and last.guard is None):
            exits.append((decision, "no match"))
        return exits


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)


def _check_jumps(tree: ast.Module, source: str) -> None:
    """Reject misplaced jumps that ``ast.parse`` accepts but Python would not run.

    CPython reports these when compiling, which we never do, so we check them
    here with the same messages: break/continue outside a loop, return outside
    a function, and a bare ``except:`` that is not the last handler.
    """
    lines = source.splitlines()

    def fail(node: ast.AST, message: str) -> None:
        text = lines[node.lineno - 1] if 0 < node.lineno <= len(lines) else None
        end_col = node.end_col_offset if node.end_col_offset is not None else node.col_offset
        raise SyntaxError(
            message,
            ("<input>", node.lineno, node.col_offset + 1, text, node.end_lineno, end_col + 1),
        )

    # Iterative depth-first walk in source order: (node, inside_loop, inside_function).
    stack: list[tuple[ast.AST, bool, bool]] = [(tree, False, False)]
    while stack:
        node, in_loop, in_function = stack.pop()

        if isinstance(node, ast.Break) and not in_loop:
            fail(node, "'break' outside loop")
        if isinstance(node, ast.Continue) and not in_loop:
            fail(node, "'continue' not properly in loop")
        if isinstance(node, ast.Return) and not in_function:
            fail(node, "'return' outside function")
        if isinstance(node, _TRY_TYPES):
            for handler in node.handlers[:-1]:
                if handler.type is None:
                    fail(handler, "default 'except:' must be last")

        children: list[tuple[ast.AST, bool, bool]] = []
        if isinstance(node, _FUNCTIONS):  # a new function: no enclosing loop
            children = [(child, False, True) for child in ast.iter_child_nodes(node)]
        elif isinstance(node, ast.ClassDef):  # class bodies are neither loop nor function
            children = [(child, False, False) for child in ast.iter_child_nodes(node)]
        elif isinstance(node, _LOOPS):
            for name, value in ast.iter_fields(node):
                inside = in_loop or name == "body"  # a loop's `else` is not inside it
                values = value if isinstance(value, list) else [value]
                children += [(v, inside, in_function) for v in values if isinstance(v, ast.AST)]
        else:
            children = [(child, in_loop, in_function) for child in ast.iter_child_nodes(node)]
        stack.extend(reversed(children))


def _parse_and_validate(source: str) -> ast.Module:
    if len(source) > MAX_CODE_CHARS:
        raise CodeTooLarge(len(source), MAX_CODE_CHARS)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. SyntaxWarning for "\d" escapes
            tree = ast.parse(source, filename="<input>", mode="exec")
    except SyntaxError as exc:  # includes IndentationError / TabError
        raise CodeSyntaxError(exc) from None
    except (RecursionError, MemoryError):
        raise FlowchartTooComplex("Code is nested too deeply to parse.") from None
    except ValueError as exc:  # e.g. null bytes on older Python versions
        raise CodeSyntaxError(SyntaxError(str(exc))) from None

    try:
        _check_jumps(tree, source)
    except SyntaxError as exc:
        raise CodeSyntaxError(exc) from None

    return tree


def python_to_flowchart_data(source: str) -> dict:
    """Return Mermaid text, node-to-line map, brief summary, details, and stats.

    Never executes the submitted Python code.
    """
    tree = _parse_and_validate(source)
    builder = _Builder()
    try:
        mermaid = builder.build(tree)
    except RecursionError:
        raise FlowchartTooComplex("Code is nested too deeply to chart.") from None

    explanation = explain_module(tree, source)
    return {
        "mermaid": mermaid,
        "node_lines": builder.node_lines,
        **explanation,
    }


def python_to_mermaid(source: str) -> str:
    """Return Mermaid flowchart text for ``source``. Never executes the code.

    Raises:
        CodeTooLarge: the source exceeds ``MAX_CODE_CHARS``.
        CodeSyntaxError: the code is not valid Python (includes line/column).
        FlowchartTooComplex: the code is too large or deeply nested.
    """
    return python_to_flowchart_data(source)["mermaid"]
