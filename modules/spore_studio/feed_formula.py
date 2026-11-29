# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Data feed formulas, Python side.

The formula language is defined by ``assets/default_assets/spore_studio/spore_feed_core.js``
(the editor and every overlay run that code). This module mirrors its parser and evaluator
so templates can be checked when they are saved or converted, and so tests can compare
both implementations on the shared cases in ``tests/fixtures/feed_formula_cases.json``.

Example: ``{gift_qty} * 60 * pick({tier}, 1:1, 2:2, 3:5)``. A missing field is 0 in math and
"" in text; dividing by zero gives 0. Nothing is ever passed to ``eval``.
"""

from __future__ import annotations

import math
import random as _random
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

FUNCTIONS: Dict[str, Tuple[int, int]] = {
    "round": (1, 2), "floor": (1, 1), "ceil": (1, 1), "abs": (1, 1), "min": (1, 99), "max": (1, 99),
    "clamp": (3, 3), "random": (2, 2), "randomf": (2, 2), "pick": (1, 99), "if": (3, 3),
    "number": (1, 2), "len": (1, 1),
}
_WORDS = {"and", "or", "not", "true", "false", "else"}
_NUM = re.compile(r"\d+\.?\d*|\.\d+")
_FIELD = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class FormulaError(Exception):
    def __init__(self, message: str, pos: int) -> None:
        super().__init__(message)
        self.message = message
        self.pos = pos


@dataclass
class Tok:
    t: str
    v: Any
    p: int


def tokenize(src: Any) -> List[Tok]:
    s = "" if src is None else str(src)
    toks: List[Tok] = []
    i = 0
    while i < len(s):
        c = s[i]
        if c.isspace():
            i += 1
            continue
        if c.isdigit() or c == ".":
            m = _NUM.match(s, i)
            if not m:
                raise FormulaError("This number isn't valid.", i)
            toks.append(Tok("num", float(m.group(0)), i))
            i = m.end()
            continue
        if c == "{":
            close = s.find("}", i)
            if close < 0:
                raise FormulaError("A field is missing its closing }.", i)
            name = s[i + 1:close].strip()
            if not _FIELD.match(name):
                raise FormulaError("Field names use letters, numbers, _ and dots, like {gift_qty}.", i)
            toks.append(Tok("field", name, i))
            i = close + 1
            continue
        if c in "\"'":
            end = s.find(c, i + 1)
            if end < 0:
                raise FormulaError("Text is missing its closing quote.", i)
            toks.append(Tok("str", s[i + 1:end], i))
            i = end + 1
            continue
        if c.isalpha() or c == "_":
            m = _NAME.match(s, i)
            word = m.group(0).lower()
            toks.append(Tok(word if word in _WORDS else "name", word, i))
            i = m.end()
            continue
        two = s[i:i + 2]
        if two in ("==", "!=", "<>", ">=", "<="):
            toks.append(Tok("op", {"==": "=", "<>": "!="}.get(two, two), i))
            i += 2
            continue
        if c in "+-*/%()<>=,:" or c in "×÷":
            v = {"×": "*", "÷": "/"}.get(c, c)
            toks.append(Tok(v if v in "(),:" else "op", v, i))
            i += 1
            continue
        raise FormulaError(f'"{c}" can\'t be used in a formula.', i)
    toks.append(Tok("end", "", len(s)))
    return toks


def parse(src: Any) -> Optional[dict]:
    toks = tokenize(src)
    pos = [0]

    def peek() -> Tok:
        return toks[pos[0]]

    def take() -> Tok:
        tok = toks[pos[0]]
        pos[0] += 1
        return tok

    def expect(t: str, msg: str) -> Tok:
        tok = take()
        if tok.t != t:
            raise FormulaError(msg, tok.p)
        return tok

    def is_op(v: str) -> bool:
        return peek().t == "op" and peek().v == v

    def or_expr() -> dict:
        left = and_expr()
        while peek().t == "or":
            take()
            left = {"k": "or", "a": left, "b": and_expr()}
        return left

    def and_expr() -> dict:
        left = not_expr()
        while peek().t == "and":
            take()
            left = {"k": "and", "a": left, "b": not_expr()}
        return left

    def not_expr() -> dict:
        if peek().t == "not":
            take()
            return {"k": "not", "a": not_expr()}
        return cmp_expr()

    def cmp_expr() -> dict:
        left = add_expr()
        tok = peek()
        if tok.t == "op" and tok.v in ("=", "!=", ">", ">=", "<", "<="):
            take()
            left = {"k": "cmp", "op": tok.v, "a": left, "b": add_expr()}
        return left

    def add_expr() -> dict:
        left = mul_expr()
        while is_op("+") or is_op("-"):
            op = take().v
            left = {"k": "bin", "op": op, "a": left, "b": mul_expr()}
        return left

    def mul_expr() -> dict:
        left = unary()
        while is_op("*") or is_op("/") or is_op("%"):
            op = take().v
            left = {"k": "bin", "op": op, "a": left, "b": unary()}
        return left

    def unary() -> dict:
        if is_op("-"):
            take()
            return {"k": "neg", "a": unary()}
        if is_op("+"):
            take()
            return unary()
        return primary()

    def primary() -> dict:
        tok = take()
        if tok.t == "num":
            return {"k": "num", "v": tok.v}
        if tok.t == "str":
            return {"k": "str", "v": tok.v}
        if tok.t == "field":
            return {"k": "field", "v": tok.v}
        if tok.t in ("true", "false"):
            return {"k": "bool", "v": tok.t == "true"}
        if tok.t == "(":
            inner = or_expr()
            expect(")", "A ( is missing its closing ).")
            return inner
        if tok.t == "name":
            if tok.v not in FUNCTIONS:
                raise FormulaError(f'"{tok.v}" isn\'t a function. Put field names in {{ }}, like {{{tok.v}}}.', tok.p)
            expect("(", f"{tok.v} needs ( after it.")
            args: List[dict] = []
            pairs: List[Tuple[dict, dict]] = []
            or_else: Optional[dict] = None
            if peek().t != ")":
                while True:
                    if tok.v == "pick" and args:
                        if peek().t == "else":
                            take()
                            expect(":", "Write else:value in pick.")
                            or_else = or_expr()
                        else:
                            key = or_expr()
                            expect(":", "pick needs key:value pairs, like 1:60.")
                            pairs.append((key, or_expr()))
                    else:
                        args.append(or_expr())
                    if peek().t == ",":
                        take()
                        continue
                    break
            expect(")", f"{tok.v}( is missing its closing ).")
            lo, hi = FUNCTIONS[tok.v]
            if not lo <= len(args) <= hi:
                count = str(lo) if lo == hi else f"{lo} to {hi}"
                raise FormulaError(f"{tok.v} takes {count} value{'' if hi == 1 else 's'}.", tok.p)
            return {"k": "call", "f": tok.v, "args": args, "pairs": pairs, "else": or_else}
        if tok.t == "end":
            raise FormulaError("The formula ends too early.", tok.p)
        raise FormulaError(f'Unexpected "{tok.v or tok.t}".', tok.p)

    if peek().t == "end":
        return None
    tree = or_expr()
    if peek().t != "end":
        raise FormulaError(f'Unexpected "{peek().v or peek().t}".', peek().p)
    return tree


def _get(obj: Any, path: str) -> Any:
    if isinstance(obj, dict) and path in obj:
        return obj[path]
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
        if cur is None:
            return None
    return cur


def _is_numeric(v: Any) -> bool:
    if isinstance(v, bool) or v is None or v == "" or isinstance(v, (dict, list)):
        return False
    if isinstance(v, (int, float)):
        return True
    try:
        float(str(v).strip())
        return str(v).strip() != ""
    except ValueError:
        return False


def num(v: Any) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else 0.0
    if _is_numeric(v):
        return float(str(v).strip())
    return 0.0


def truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if v is None:
        return False
    return str(v).strip().lower() not in ("", "0", "false", "no")


def _same(a: Any, b: Any) -> bool:
    if _is_numeric(a) and _is_numeric(b):
        return num(a) == num(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return truthy(a) == truthy(b)
    return str("" if a is None else a).lower() == str("" if b is None else b).lower()


def _round(x: float, digits: int = 0) -> float:
    """JS Math.round semantics (half up), used so both sides agree."""
    p = 10 ** digits
    return math.floor(x * p + 0.5) / p


def evaluate(tree: Optional[dict], ctx: Dict[str, Any], rand: Callable[[], float] = _random.random) -> Any:
    def ev(n: dict) -> Any:
        k = n["k"]
        if k in ("num", "str", "bool"):
            return n["v"]
        if k == "field":
            raw = _get(ctx, n["v"])
            if raw is None:
                return ""
            return len(raw) if isinstance(raw, list) else raw
        if k == "neg":
            return -num(ev(n["a"]))
        if k == "not":
            return not truthy(ev(n["a"]))
        if k == "and":
            return truthy(ev(n["a"])) and truthy(ev(n["b"]))
        if k == "or":
            return truthy(ev(n["a"])) or truthy(ev(n["b"]))
        if k == "cmp":
            a, b = ev(n["a"]), ev(n["b"])
            op = n["op"]
            if op == "=":
                return _same(a, b)
            if op == "!=":
                return not _same(a, b)
            x, y = num(a), num(b)
            return {">": x > y, ">=": x >= y, "<": x < y, "<=": x <= y}[op]
        if k == "bin":
            a, b = ev(n["a"]), ev(n["b"])
            op = n["op"]
            if op == "+" and not (_is_numeric(a) and _is_numeric(b)) and (isinstance(a, str) or isinstance(b, str)) \
                    and (a != "" or b != ""):
                return f"{a}{b}"
            x, y = num(a), num(b)
            if op == "+":
                out = x + y
            elif op == "-":
                out = x - y
            elif op == "*":
                out = x * y
            elif op == "/":
                out = 0.0 if y == 0 else x / y
            else:
                out = 0.0 if y == 0 else math.fmod(x, y)
            return _round(out, 9)
        if k == "call":
            return call(n)
        return ""

    def call(n: dict) -> Any:
        f = n["f"]
        if f == "if":
            return ev(n["args"][1]) if truthy(ev(n["args"][0])) else ev(n["args"][2])
        if f == "pick":
            key = ev(n["args"][0])
            for k_node, v_node in n["pairs"]:
                if _same(key, ev(k_node)):
                    return ev(v_node)
            return ev(n["else"]) if n["else"] else 0
        vals = [ev(a) for a in n["args"]]
        if f == "number":
            return num(vals[0]) if _is_numeric(vals[0]) else (num(vals[1]) if len(vals) > 1 else 0)
        if f == "len":
            arg = n["args"][0]
            raw = _get(ctx, arg["v"]) if arg["k"] == "field" else vals[0]
            return len(raw) if isinstance(raw, list) else len(str("" if raw is None else raw))
        ns = [num(v) for v in vals]
        if f == "round":
            digits = max(0, min(6, int(_round(ns[1])))) if len(ns) > 1 else 0
            return _round(ns[0], digits)
        if f == "floor":
            return float(math.floor(ns[0]))
        if f == "ceil":
            return float(math.ceil(ns[0]))
        if f == "abs":
            return abs(ns[0])
        if f == "min":
            return min(ns)
        if f == "max":
            return max(ns)
        if f == "clamp":
            lo, hi = min(ns[1], ns[2]), max(ns[1], ns[2])
            return min(max(ns[0], lo), hi)
        if f == "random":
            lo, hi = math.ceil(min(ns[0], ns[1])), math.floor(max(ns[0], ns[1]))
            return float(lo if hi < lo else lo + math.floor(rand() * (hi - lo + 1)))
        if f == "randomf":
            lo, hi = min(ns[0], ns[1]), max(ns[0], ns[1])
            return _round(lo + rand() * (hi - lo), 2)
        return ""

    return ev(tree) if tree else ""


def check(src: Any) -> Tuple[bool, str, int]:
    """(ok, message, position) for a formula; an empty formula is fine."""
    try:
        parse(src)
    except FormulaError as exc:
        return False, exc.message, exc.pos
    return True, "", -1


def fields(src: Any) -> List[str]:
    """Field names a formula reads, in order of first use ([] when it doesn't parse)."""
    try:
        tree = parse(src)
    except FormulaError:
        return []
    found: List[str] = []

    def walk(n: Optional[dict]) -> None:
        if not n:
            return
        if n["k"] == "field" and n["v"] not in found:
            found.append(n["v"])
        for key in ("a", "b", "else"):
            walk(n.get(key))
        for arg in n.get("args") or []:
            walk(arg)
        for k_node, v_node in n.get("pairs") or []:
            walk(k_node)
            walk(v_node)

    walk(tree)
    return found


def run(src: Any, ctx: Optional[Dict[str, Any]] = None, rand: Callable[[], float] = _random.random) -> Any:
    """Evaluate; raises :class:`FormulaError` when the formula doesn't parse."""
    return evaluate(parse(src), ctx or {}, rand)


def run_number(src: Any, ctx: Optional[Dict[str, Any]] = None, rand: Callable[[], float] = _random.random) -> float:
    try:
        return num(run(src, ctx, rand))
    except FormulaError:
        return 0.0
