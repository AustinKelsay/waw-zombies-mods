"""Shared WaW 1.7 lexer, AST, and recursive-descent parser."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .values import GscSyntaxError, UNDEFINED


@dataclass(frozen=True)
class Token:
    kind: str
    value: Any
    line: int


KEYWORDS = {
    "if",
    "else",
    "for",
    "while",
    "return",
    "true",
    "false",
    "undefined",
    "break",
    "continue",
}

FORBIDDEN_WAW17_KEYWORDS = {"foreach"}

TWO_CHAR_OPS = {
    "==",
    "!=",
    "<=",
    ">=",
    "&&",
    "||",
    "+=",
    "-=",
    "*=",
    "/=",
    "++",
    "--",
    "::",
}

SINGLE_CHAR_OPS = set("+-*/%<>=!.,;(){}[]")


def tokenize(source: str, filename: str = "<gsc>") -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(source)
    line = 1

    while i < n:
        ch = source[i]

        # Whitespace
        if ch in " \t\r":
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue

        # Line comment //
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            i += 2
            while i < n and source[i] != "\n":
                i += 1
            continue

        # Block comment /* ... */
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                if source[i] == "\n":
                    line += 1
                i += 1
            i += 2
            continue

        # Animtree directives: `#using_animtree( "tree" );` is skipped; `#animtree` reads as a
        # string token so UseAnimTree( #animtree ) runs in the harness.
        if ch == "#":
            if source.startswith("#using_animtree", i):
                while i < n and source[i] != ";":
                    if source[i] == "\n":
                        line += 1
                    i += 1
                i += 1
                continue
            if source.startswith("#animtree", i):
                tokens.append(Token("STRING", "#animtree", line))
                i += len("#animtree")
                continue

        # Anim literal `%name` in operand position (e.g. SetAnim( %pb_stand_alert )) reads as the
        # string "%name"; after an operand `%` stays the modulo operator.
        if (
            ch == "%"
            and i + 1 < n
            and (source[i + 1].isalpha() or source[i + 1] == "_")
            and (not tokens or tokens[-1].kind not in ("IDENT", "NUMBER", "STRING", ")", "]"))
        ):
            start = i
            i += 1
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
            tokens.append(Token("STRING", source[start:i], line))
            continue

        # String literal; a localized string (&"REFERENCE", e.g. a stock Power-up hint) keeps its "&" prefix.
        localized = ch == "&" and i + 1 < n and source[i + 1] == '"'
        if ch == '"' or localized:
            start_line = line
            i += 2 if localized else 1
            chars: list[str] = ["&"] if localized else []
            while i < n and source[i] != '"':
                if source[i] == "\\":
                    i += 1
                    if i >= n:
                        raise GscSyntaxError(f"{filename}:{start_line}: unterminated string escape")
                    esc = source[i]
                    escape_map = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
                    chars.append(escape_map.get(esc, esc))
                    i += 1
                else:
                    if source[i] == "\n":
                        line += 1
                    chars.append(source[i])
                    i += 1
            if i >= n:
                raise GscSyntaxError(f"{filename}:{start_line}: unterminated string literal")
            i += 1  # closing quote
            tokens.append(Token("STRING", "".join(chars), start_line))
            continue

        # Number literal (int or float)
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            start = i
            is_float = False
            while i < n and source[i].isdigit():
                i += 1
            if i < n and source[i] == ".":
                is_float = True
                i += 1
                while i < n and source[i].isdigit():
                    i += 1
            raw = source[start:i]
            tokens.append(Token("NUMBER", float(raw) if is_float else int(raw), line))
            continue

        # Identifier or module path (e.g. maps\_gauntlet_rules)
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (source[i].isalnum() or source[i] in "_\\"):
                i += 1
            word = source[start:i]
            lower = word.lower()
            if lower in FORBIDDEN_WAW17_KEYWORDS:
                raise GscSyntaxError(
                    f"{filename}:{line}: '{word}' is not valid in CoD:WaW 1.7 GSC; use an indexed for-loop"
                )
            if lower in KEYWORDS:
                tokens.append(Token(lower.upper(), lower, line))
            else:
                tokens.append(Token("IDENT", word, line))
            continue

        # Two-character operators
        if i + 1 < n and source[i : i + 2] in TWO_CHAR_OPS:
            op = source[i : i + 2]
            tokens.append(Token(op, op, line))
            i += 2
            continue

        # Single-character operators
        if ch in SINGLE_CHAR_OPS:
            tokens.append(Token(ch, ch, line))
            i += 1
            continue

        raise GscSyntaxError(f"{filename}:{line}: unexpected character {ch!r}")

    tokens.append(Token("EOF", None, line))
    return tokens


# ---------------------------------------------------------------------------
# AST Nodes
# ---------------------------------------------------------------------------

@dataclass
class FunctionDef:
    name: str
    params: list[str]
    body: BlockStmt
    line: int


@dataclass
class BlockStmt:
    statements: list[Any]


@dataclass
class IfStmt:
    cond: Any
    then_branch: Any
    else_branch: Any | None


@dataclass
class ForStmt:
    init: Any | None
    cond: Any | None
    step: Any | None
    body: Any


@dataclass
class WhileStmt:
    cond: Any
    body: Any


@dataclass
class ReturnStmt:
    value: Any | None


@dataclass
class BreakStmt:
    pass


@dataclass
class ContinueStmt:
    pass


@dataclass
class ExprStmt:
    expr: Any


@dataclass
class AssignExpr:
    target: Any
    op: str
    value: Any


@dataclass
class PostfixUpdateExpr:
    target: Any
    op: str  # "++" or "--"


@dataclass
class BinaryExpr:
    op: str
    left: Any
    right: Any


@dataclass
class UnaryExpr:
    op: str
    operand: Any


@dataclass
class CallExpr:
    module_path: str | None
    func_name: str
    args: list[Any]
    line: int


@dataclass
class FieldAccess:
    obj: Any
    field: str


@dataclass
class IndexAccess:
    obj: Any
    index: Any


@dataclass
class VarRef:
    name: str


@dataclass
class Literal:
    value: Any


@dataclass
class ArrayLiteral:
    pass


@dataclass
class FuncPtrExpr:
    module_path: str | None
    func_name: str
    line: int


@dataclass
class IndirectCallExpr:
    receiver: Any | None
    fn_expr: Any
    args: list[Any]
    threaded: bool
    line: int


@dataclass
class MethodCallExpr:
    receiver: Any
    method_name: str
    args: list[Any]
    threaded: bool
    line: int


@dataclass
class ThreadCallExpr:
    module_path: str | None
    func_name: str
    args: list[Any]
    line: int


@dataclass
class VectorExpr:
    x: Any
    y: Any
    z: Any


# ---------------------------------------------------------------------------
# Recursive-Descent Parser
# ---------------------------------------------------------------------------

class Parser:
    def __init__(self, tokens: list[Token], filename: str) -> None:
        self.tokens = tokens
        self.pos = 0
        self.filename = filename

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def match(self, *kinds: str) -> Token | None:
        tok = self.peek()
        if tok.kind in kinds:
            self.pos += 1
            return tok
        return None

    def expect(self, kind: str) -> Token:
        tok = self.peek()
        if tok.kind != kind:
            raise GscSyntaxError(
                f"{self.filename}:{tok.line}: expected {kind!r}, got {tok.kind!r} ({tok.value!r})"
            )
        self.pos += 1
        return tok

    def parse_module(self) -> dict[str, FunctionDef]:
        functions: dict[str, FunctionDef] = {}
        while self.peek().kind != "EOF":
            fn = self.parse_function()
            key = fn.name.lower()
            if key in functions:
                raise GscSyntaxError(f"{self.filename}:{fn.line}: duplicate function {fn.name!r}")
            functions[key] = fn
        return functions

    def parse_function(self) -> FunctionDef:
        name_tok = self.expect("IDENT")
        self.expect("(")
        params: list[str] = []
        if self.peek().kind != ")":
            params.append(self.expect("IDENT").value)
            while self.match(","):
                params.append(self.expect("IDENT").value)
        self.expect(")")
        body = self.parse_block()
        return FunctionDef(name=name_tok.value, params=params, body=body, line=name_tok.line)

    def parse_block(self) -> BlockStmt:
        self.expect("{")
        stmts: list[Any] = []
        while self.peek().kind != "}":
            if self.peek().kind == "EOF":
                raise GscSyntaxError(f"{self.filename}: unexpected EOF inside block")
            stmts.append(self.parse_stmt())
        self.expect("}")
        return BlockStmt(stmts)

    def parse_stmt(self) -> Any:
        tok = self.peek()
        if tok.kind == "{":
            return self.parse_block()
        if tok.kind == "IF":
            return self.parse_if()
        if tok.kind == "FOR":
            return self.parse_for()
        if tok.kind == "WHILE":
            return self.parse_while()
        if tok.kind == "RETURN":
            self.pos += 1
            if self.match(";"):
                return ReturnStmt(None)
            val = self.parse_expr()
            self.expect(";")
            return ReturnStmt(val)
        if tok.kind == "BREAK":
            self.pos += 1
            self.expect(";")
            return BreakStmt()
        if tok.kind == "CONTINUE":
            self.pos += 1
            self.expect(";")
            return ContinueStmt()
        if tok.kind == "IDENT" and self.peek(1).kind != "(":
            name = tok.value.lower()
            if name == "wait" or (name == "waitframe" and self.peek(1).kind == ";"):
                self.pos += 1
                args = [self.parse_expr()] if name == "wait" else []
                self.expect(";")
                return ExprStmt(CallExpr(None, name, args, tok.line))
        if tok.kind == ";":
            self.pos += 1
            return BlockStmt([])
        expr = self.parse_expr()
        self.expect(";")
        return ExprStmt(expr)

    def parse_if(self) -> IfStmt:
        self.expect("IF")
        self.expect("(")
        cond = self.parse_expr()
        self.expect(")")
        then_branch = self.parse_stmt()
        else_branch = None
        if self.match("ELSE"):
            else_branch = self.parse_stmt()
        return IfStmt(cond=cond, then_branch=then_branch, else_branch=else_branch)

    def parse_for(self) -> ForStmt:
        self.expect("FOR")
        self.expect("(")
        init = None if self.peek().kind == ";" else self.parse_expr()
        self.expect(";")
        cond = None if self.peek().kind == ";" else self.parse_expr()
        self.expect(";")
        step = None if self.peek().kind == ")" else self.parse_expr()
        self.expect(")")
        body = self.parse_stmt()
        return ForStmt(init=init, cond=cond, step=step, body=body)

    def parse_while(self) -> WhileStmt:
        self.expect("WHILE")
        self.expect("(")
        cond = self.parse_expr()
        self.expect(")")
        body = self.parse_stmt()
        return WhileStmt(cond=cond, body=body)

    def parse_expr(self) -> Any:
        return self.parse_assignment()

    def parse_assignment(self) -> Any:
        left = self.parse_or()
        op_tok = self.match("=", "+=", "-=", "*=", "/=")
        if op_tok is not None:
            right = self.parse_assignment()
            return AssignExpr(target=left, op=op_tok.kind, value=right)
        return left

    def parse_or(self) -> Any:
        expr = self.parse_and()
        while self.match("||"):
            right = self.parse_and()
            expr = BinaryExpr("||", expr, right)
        return expr

    def parse_and(self) -> Any:
        expr = self.parse_equality()
        while self.match("&&"):
            right = self.parse_equality()
            expr = BinaryExpr("&&", expr, right)
        return expr

    def parse_equality(self) -> Any:
        expr = self.parse_relational()
        while True:
            op = self.match("==", "!=")
            if op is None:
                break
            expr = BinaryExpr(op.kind, expr, self.parse_relational())
        return expr

    def parse_relational(self) -> Any:
        expr = self.parse_additive()
        while True:
            op = self.match("<", "<=", ">", ">=")
            if op is None:
                break
            expr = BinaryExpr(op.kind, expr, self.parse_additive())
        return expr

    def parse_additive(self) -> Any:
        expr = self.parse_multiplicative()
        while True:
            op = self.match("+", "-")
            if op is None:
                break
            expr = BinaryExpr(op.kind, expr, self.parse_multiplicative())
        return expr

    def parse_multiplicative(self) -> Any:
        expr = self.parse_unary()
        while True:
            op = self.match("*", "/", "%")
            if op is None:
                break
            expr = BinaryExpr(op.kind, expr, self.parse_unary())
        return expr

    def parse_unary(self) -> Any:
        op = self.match("!", "-", "+")
        if op is not None:
            return UnaryExpr(op.kind, self.parse_unary())
        return self.parse_postfix()

    def _parse_call_target(self) -> CallExpr:
        tok = self.expect("IDENT")
        if self.match("::"):
            fn_tok = self.expect("IDENT")
            args = self.parse_arg_list()
            return CallExpr(
                module_path=tok.value,
                func_name=fn_tok.value,
                args=args,
                line=fn_tok.line,
            )
        args = self.parse_arg_list()
        return CallExpr(module_path=None, func_name=tok.value, args=args, line=tok.line)

    def _parse_indirect_call(self, receiver: Any | None, threaded: bool) -> IndirectCallExpr:
        open_tok = self.expect("[")
        self.expect("[")
        fn_expr = self.parse_expr()
        self.expect("]")
        self.expect("]")
        args = self.parse_arg_list()
        return IndirectCallExpr(
            receiver=receiver,
            fn_expr=fn_expr,
            args=args,
            threaded=threaded,
            line=open_tok.line,
        )

    def parse_postfix(self) -> Any:
        expr = self.parse_primary()
        while True:
            if self.match("."):
                field = self.expect("IDENT").value
                expr = FieldAccess(expr, field)
            elif self.peek().kind == "[" and self.peek(1).kind == "[":
                # Handle `ent [[ fn ]]( args )` BEFORE single-bracket indexing
                expr = self._parse_indirect_call(receiver=expr, threaded=False)
            elif self.match("["):
                idx = self.parse_expr()
                self.expect("]")
                expr = IndexAccess(expr, idx)
            elif self.peek().kind in ("++", "--"):
                op = self.match("++", "--")
                assert op is not None
                expr = PostfixUpdateExpr(expr, op.kind)
            elif self.peek().kind == "IDENT":
                lower = self.peek().value.lower()
                if lower == "thread":
                    self.pos += 1
                    if self.peek().kind == "[" and self.peek(1).kind == "[":
                        expr = self._parse_indirect_call(receiver=expr, threaded=True)
                        continue
                    target = self._parse_call_target()
                    expr = MethodCallExpr(
                        receiver=expr,
                        method_name=(
                            f"{target.module_path}::{target.func_name}"
                            if target.module_path
                            else target.func_name
                        ),
                        args=target.args,
                        threaded=True,
                        line=target.line,
                    )
                    continue
                if self.peek(1).kind == "::":
                    target = self._parse_call_target()
                    expr = MethodCallExpr(
                        receiver=expr,
                        method_name=f"{target.module_path}::{target.func_name}",
                        args=target.args,
                        threaded=False,
                        line=target.line,
                    )
                    continue
                if self.peek(1).kind == "(":
                    method_tok = self.expect("IDENT")
                    args = self.parse_arg_list()
                    expr = MethodCallExpr(
                        receiver=expr,
                        method_name=method_tok.value,
                        args=args,
                        threaded=False,
                        line=method_tok.line,
                    )
                    continue
                break
            else:
                break
        return expr

    def parse_primary(self) -> Any:
        tok = self.peek()
        if tok.kind == "NUMBER":
            self.pos += 1
            return Literal(tok.value)
        if tok.kind == "STRING":
            self.pos += 1
            return Literal(tok.value)
        if tok.kind == "TRUE":
            self.pos += 1
            return Literal(True)
        if tok.kind == "FALSE":
            self.pos += 1
            return Literal(False)
        if tok.kind == "UNDEFINED":
            self.pos += 1
            return Literal(UNDEFINED)
        if tok.kind == "[" and self.peek(1).kind != "[":
            self.pos += 1
            self.expect("]")
            return ArrayLiteral()
        if tok.kind == "IDENT" and tok.value.lower() == "thread":
            self.pos += 1
            if self.peek().kind == "[" and self.peek(1).kind == "[":
                return self._parse_indirect_call(receiver=None, threaded=True)
            call = self._parse_call_target()
            return ThreadCallExpr(call.module_path, call.func_name, call.args, call.line)
        # Parenthesized expression OR WaW 1.7 3D vector literal `( x, y, z )`
        if tok.kind == "(":
            self.pos += 1
            first = self.parse_expr()
            if self.match(","):
                second = self.parse_expr()
                self.expect(",")
                third = self.parse_expr()
                self.expect(")")
                return VectorExpr(first, second, third)
            self.expect(")")
            return first
        # Function pointer literal: `::func_name`
        if tok.kind == "::":
            self.pos += 1
            fn_tok = self.expect("IDENT")
            return FuncPtrExpr(module_path=None, func_name=fn_tok.value, line=fn_tok.line)
        # Indirect call without receiver: `[[ fn ]]( args )`
        if tok.kind == "[" and self.peek(1).kind == "[":
            return self._parse_indirect_call(receiver=None, threaded=False)
        # Module function pointer vs call: `maps\_mod::fn` vs `maps\_mod::fn(...)`
        if tok.kind == "IDENT" and self.peek(1).kind == "::":
            mod_tok = self.expect("IDENT")
            self.expect("::")
            fn_tok = self.expect("IDENT")
            if self.peek().kind == "(":
                args = self.parse_arg_list()
                return CallExpr(
                    module_path=mod_tok.value,
                    func_name=fn_tok.value,
                    args=args,
                    line=fn_tok.line,
                )
            return FuncPtrExpr(
                module_path=mod_tok.value,
                func_name=fn_tok.value,
                line=fn_tok.line,
            )
        if tok.kind == "IDENT":
            self.pos += 1
            if self.peek().kind == "(":
                args = self.parse_arg_list()
                return CallExpr(None, tok.value, args, tok.line)
            return VarRef(tok.value)
        raise GscSyntaxError(
            f"{self.filename}:{tok.line}: unexpected token {tok.kind!r} ({tok.value!r})"
        )

    def parse_arg_list(self) -> list[Any]:
        self.expect("(")
        args: list[Any] = []
        if self.peek().kind != ")":
            args.append(self.parse_expr())
            while self.match(","):
                args.append(self.parse_expr())
        self.expect(")")
        return args


def parse_source(source: str, filename: str = "<gsc>") -> dict[str, FunctionDef]:
    return Parser(tokenize(source, filename), filename).parse_module()
