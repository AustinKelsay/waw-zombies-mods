"""Static thread-scope checks for WaW map scripts."""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from typing import Any, Iterator

from .parser import (
    BlockStmt, BreakStmt, CallExpr, ContinueStmt, ExprStmt, FieldAccess, ForStmt,
    FuncPtrExpr, FunctionDef, IfStmt, IndexAccess, IndirectCallExpr, Literal, MethodCallExpr,
    ReturnStmt, VarRef, WhileStmt,
)

LIFECYCLE_FUNCTIONS = {"main", "round_start", "round_think"}
Call = (CallExpr, MethodCallExpr)


@dataclass(frozen=True)
class Finding:
    rule: str
    module: str
    function: str
    line: int
    detail: str
    event: str | None = None

    def __str__(self) -> str:
        return f"{self.module}.gsc:{self.line}: {self.rule} in {self.function}(): {self.detail}"


def walk(node: Any) -> Iterator[Any]:
    yield node
    if isinstance(node, list):
        for item in node:
            yield from walk(item)
    elif is_dataclass(node):
        for field in fields(node):
            yield from walk(getattr(node, field.name))


def call_name(node: Any) -> str | None:
    if isinstance(node, CallExpr) and node.module_path is None:
        return node.func_name.lower()
    if isinstance(node, MethodCallExpr) and not node.threaded:
        return node.method_name.lower()
    return None


def event_name(node: Any) -> str | None:
    if isinstance(node, Call) and node.args:
        first = node.args[0]
        if isinstance(first, Literal) and isinstance(first.value, str):
            return first.value
    return None


def _module_key(path: str) -> str:
    return path.replace("\\", "/").lower().removesuffix(".gsc")


def _sync_target(node: Any, module: str) -> tuple[str, str] | None:
    if isinstance(node, CallExpr):
        return _module_key(node.module_path or module), node.func_name.lower()
    if isinstance(node, MethodCallExpr) and not node.threaded:
        path, _, name = node.method_name.lower().rpartition("::")
        return _module_key(path or module), name
    if isinstance(node, IndirectCallExpr) and not node.threaded and isinstance(node.fn_expr, FuncPtrExpr):
        return _module_key(node.fn_expr.module_path or module), node.fn_expr.func_name.lower()
    return None


def _lifecycle_findings(modules: dict[str, dict[str, FunctionDef]]) -> Iterator[Finding]:
    """Follow resolvable synchronous calls while keeping child threads separate."""
    pending = [(module, name) for module, funcs in modules.items() for name in funcs
               if name in LIFECYCLE_FUNCTIONS]
    visited = set()
    while pending:
        module, name = pending.pop()
        if (module, name) in visited:
            continue
        visited.add((module, name))
        fn = modules.get(module, {}).get(name)
        if fn is None:
            continue
        for node in walk(fn.body):
            if call_name(node) == "endon":
                yield Finding("lifecycle-endon", module, name, node.line,
                              "endon binds to the engine lifecycle thread")
            target = _sync_target(node, module)
            if target is not None:
                pending.append(target)


def _notify_followed_by_work(stmt: Any, tail: bool) -> Iterator[Any]:
    if isinstance(stmt, BlockStmt):
        for child in reversed(stmt.statements):
            if isinstance(child, ReturnStmt) and isinstance(child.value, (type(None), Literal, VarRef)):
                # A guard branch can terminate with a side-effect-free return.
                tail = True
            elif not (isinstance(child, BlockStmt) and not child.statements):
                yield from _notify_followed_by_work(child, tail)
                tail = False
    elif isinstance(stmt, IfStmt):
        yield from _notify_followed_by_work(stmt.then_branch, tail)
        yield from _notify_followed_by_work(stmt.else_branch, tail)
        yield from (node for node in walk(stmt.cond) if call_name(node) == "notify")
    elif isinstance(stmt, (ForStmt, WhileStmt)):
        # Loop continuation itself is work after the notify.
        yield from _notify_followed_by_work(stmt.body, False)
        if isinstance(stmt, ForStmt):
            yield from (node for node in walk(stmt.init) if call_name(node) == "notify")
            yield from (node for node in walk(stmt.step) if call_name(node) == "notify")
        yield from (node for node in walk(stmt.cond) if call_name(node) == "notify")
    else:
        for node in walk(stmt):
            if call_name(node) == "notify" and not (tail and isinstance(stmt, ExprStmt) and node is stmt.expr):
                yield node


def _receiver(call: Any) -> Any:
    return call.receiver if isinstance(call, MethodCallExpr) else VarRef("self")


def _receiver_key(receiver: Any) -> str:
    # GSC identifiers are case-insensitive. Preserve case inside string literals.
    if isinstance(receiver, VarRef):
        return receiver.name.lower()
    if isinstance(receiver, FieldAccess):
        return f"{_receiver_key(receiver.obj)}.{receiver.field.lower()}"
    if isinstance(receiver, IndexAccess):
        return f"{_receiver_key(receiver.obj)}[{_receiver_key(receiver.index)}]"
    return repr(receiver)


def _wait_loop_findings(module: str, fn: FunctionDef) -> Iterator[Finding]:
    findings = []

    def check_waits(expr: Any, guards: set[tuple[str, str]]) -> None:
        for node in walk(expr):
            if not (call_name(node) or "").startswith("waittill"):
                continue
            receiver = _receiver_key(_receiver(node))
            required = {("level", "end_game")}
            if receiver != "level":
                # Station world triggers terminate on entity death.
                event = "death" if receiver.endswith(".trigger") else "disconnect"
                required.add((receiver, event))
            for owner, event in sorted(required - guards):
                findings.append(Finding("unguarded-wait-loop", module, fn.name, node.line,
                                        f'missing {owner} endon("{event}") before wait'))

    def check(stmt: Any, guards: set[tuple[str, str]], in_loop: bool) -> set[tuple[str, str]] | None:
        if isinstance(stmt, BlockStmt):
            for child in stmt.statements:
                guards = check(child, guards, in_loop)
                if guards is None:
                    break
            return guards

        if isinstance(stmt, IfStmt):
            if in_loop:
                check_waits(stmt.cond, guards)
            then = check(stmt.then_branch, guards, in_loop)
            otherwise = check(stmt.else_branch, guards, in_loop)
            if then is None:
                return otherwise
            if otherwise is None:
                return then
            return then & otherwise

        if isinstance(stmt, (ForStmt, WhileStmt)):
            unbounded = stmt.cond is None or (isinstance(stmt.cond, Literal) and bool(stmt.cond.value))
            if in_loop and isinstance(stmt, ForStmt):
                check_waits(stmt.init, guards)
            if in_loop or unbounded:
                check_waits(stmt.cond, guards)
            body_guards = check(stmt.body, guards, in_loop or unbounded)
            if (in_loop or unbounded) and isinstance(stmt, ForStmt):
                check_waits(stmt.step, body_guards if body_guards is not None else guards)
            return guards

        if isinstance(stmt, ReturnStmt) and in_loop:
            check_waits(stmt.value, guards)
        if isinstance(stmt, (BreakStmt, ContinueStmt, ReturnStmt)):
            return None

        if isinstance(stmt, ExprStmt):
            if in_loop:
                check_waits(stmt.expr, guards)
            if call_name(stmt.expr) == "endon" and (event := event_name(stmt.expr)) is not None:
                return guards | {(_receiver_key(_receiver(stmt.expr)), event)}
        return guards

    check(fn.body, set(), False)
    yield from findings


def lint_concurrency(modules: dict[str, dict[str, FunctionDef]]) -> list[Finding]:
    """Check parsed scripts. Dynamic function pointers and event names are opaque."""
    modules = {_module_key(name): functions for name, functions in modules.items()}
    findings = list(_lifecycle_findings(modules))
    for module, functions in modules.items():
        registered = {event for fn in functions.values() for node in walk(fn.body)
                      if call_name(node) == "endon" and (event := event_name(node)) is not None}
        for fn in functions.values():
            for notify in _notify_followed_by_work(fn.body, tail=True):
                event = event_name(notify)
                if event in registered:
                    findings.append(Finding("nonterminal-notify", module, fn.name, notify.line,
                                            f'work follows notify("{event}")', event))
            findings.extend(_wait_loop_findings(module, fn))
    return sorted(findings, key=lambda issue: (issue.module, issue.line, issue.rule, issue.detail))
