#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Bring the shell of a saved overlay up to date.

Every Spore Studio overlay is a copy of ``queue_alert.html`` or ``instant_alert.html``
with generated blocks in it. A save rebuilds those blocks, but the part around them (the
"shell": the alert queue and the show / hide / sound helpers) used to stay as it was on
the day the overlay was made, so fixes to it never arrived.

``upgrade_shell`` replaces the shell with today's. To keep what somebody wrote in the
file by hand, it looks at each top-level statement of the old shell:

- one that Mycelian shipped at some time (its fingerprint is in ``KNOWN``) is replaced;
- a helper that was changed by hand stays as it is, in the place of today's helper;
- anything else is an addition and is kept, after the helpers.

The generated blocks and the Advanced JS between ``user-begin`` and ``user-end`` are
never touched here.

``KNOWN`` must hold the fingerprint of every statement the two boilerplates ever had.
After a change to a boilerplate, run ``python tests/modules/test_spore_studio__shell_upgrade.py``:
it adds the new ones (and never removes an old one). The test fails when that was forgotten.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Dict, List, NamedTuple, Optional, Tuple

_DOM_END = "<!-- SPORE_STUDIO:dom-end -->"
_RUNTIME_BEGIN = "// SPORE_STUDIO:data-runtime-begin"
_AUTO_BEGIN = "// SPORE_STUDIO:auto-begin"
_AUTO_END = "// SPORE_STUDIO:auto-end"
_USER_BEGIN = "// SPORE_STUDIO:user-begin"
_STYLES_BEGIN = "<!-- SPORE_STUDIO:styles-begin -->"

_ROOT_NAME_RE = re.compile(r'data-mycelian-template="([^"<>]*)"')
_HEADER_RE = re.compile(
    r"<!--\s*Mycelian Spore Studio - (?:queue|instant)_alert boilerplate\s*?\r?\n"
    r"\s*Generated for:[^\r\n]*\r?\n\s*Alert system: [^\r\n]*\r?\n-->"
)
_SHELL_STYLE_RE = re.compile(r'<style id="spore-studio-styles">.*?</style>', re.DOTALL)
# Only the overlay's own name differs between two copies of the same statement.
_LOG_NAME_RE = re.compile(r"'\[[^'\]]*\]")
_OWN_NAME_RE = re.compile(r"(name = = =|__t \| \|) '[^']*'")

# Fingerprints of every statement (and style block) the boilerplates ever had.
KNOWN = frozenset("""
006a8f20eb 019722c3f0 078f6683c6 088b4f3f15 0938300ae0 0a240e825c 0a9d1dd9ac 0d2ec33d5c 10449710fe
13a95acfad 1508ed74f3 153c0b1678 172c020ae1 178578c8f1 199371f4a1 20790d05a9 2349fdfa46 2789007145
27d94df129 2b8944d32f 2ed445331d 2eee52a6c6 31f88a67ad 34ae0f6207 35cf3e1dce 3609f1ef2a 390c5db6b9
3a96c2db93 3debd034b7 44385794db 451bf28ea0 48a8772162 4a17ba5316 4c27e1ef08 4fad859a76 4ffe948e20
506978867a 50c186ec4d 518139ba6e 51b8238d41 536cf4c608 547a599828 55cba6d79a 5a502f164b 5b0e6126de
5e86371390 625ec9a7f2 6b6e676b40 6fbc38858c 701f4dfbee 72e91abdac 7380c76134 74c1fdcd21 78f7f44559
7d1f69ddc7 7fb4d9d56b 871fc1f05e 87454bb445 88f571cdc4 8c8589f506 8f3b21b7b0 9233a62879 9247868cc2
948e1e0afb 96bb1f929c 997e015937 9b5660c1a0 9cb6dadb70 9cebd20e97 9edfbbbe26 a027fa69f0 a1e674ca69
a883cc8c40 a9bc58ded4 ac533e9d5c ac8afc0875 affe91ac0a b0d55d8b9b b112c51e84 b1fd78605d b2201523c8
b281d0c427 b318855bd8 b55afa82d0 b88e1446e7 bbf32ddb02 c1dc3eb2b6 c321eb03e0 c5c3f2b330 c7d100ee7d
cd29af6234 ce4b4b1a5a cea98f81e9 cfcd4ac71b d00f31d947 d369c55f37 dba7dd4eec dd957c1992 decfef54aa
e1900cdeb9 e2f73e6619 e435bebae5 e70c83edf1 e870da76ae e94fe3f606 e9b81bf2bb f1a3e8e628 f296f91b40
f36eac9912 f4a660f211 f7a38b961e faca3173f5
""".split())


class Statement(NamedTuple):
    key: str  # what it declares or listens to, e.g. "sporeShow" or "on:next_alert"
    text: str  # with the comments and blank lines before it
    mark: str  # fingerprint of the code without comments and spacing


def _skip_quoted(js: str, i: int) -> int:
    """Index after the string, template text or regular expression that starts at ``i``."""
    quote, in_class, n = js[i], False, len(js)
    i += 1
    while i < n:
        c = js[i]
        if c == "\\":
            i += 2
            continue
        if c == "\n" and quote != "`":
            raise ValueError("text runs over the end of the line")
        if quote == "/":
            in_class = c == "[" or (in_class and c != "]")
        if c == quote and not in_class:
            return i + 1
        i += 1
    raise ValueError("text without an end")


def _tokens(js: str) -> List[Tuple[int, int, str]]:
    """``(start, end, text)`` of each piece of code: words, strings, marks. No comments or spaces."""
    out: List[Tuple[int, int, str]] = []
    i, n = 0, len(js)
    while i < n:
        c = js[i]
        if c.isspace():
            i += 1
            continue
        two = js[i:i + 2]
        if two == "//":
            end = js.find("\n", i)
            i = n if end < 0 else end
            continue
        if two == "/*":
            end = js.find("*/", i + 2)
            if end < 0:
                raise ValueError("comment without an end")
            i = end + 2
            continue
        start = i
        before = out[-1][2] if out else ""
        if c in "'\"`" or (c == "/" and (not before or before in "(,=:[!&|?{};+-*%<>~^" or before == "return")):
            i = _skip_quoted(js, i)
        elif c.isalnum() or c in "_$":
            while i < n and (js[i].isalnum() or js[i] in "_$"):
                i += 1
        else:
            i += 1
        out.append((start, i, js[start:i]))
    return out


_BLOCK_WORDS = ("function", "async", "class", "if", "for", "while", "do", "switch", "try", "{")
_GOES_ON = ("else", "catch", "finally", "while")
# Words after which the statement goes on, and words that carry one on after a line break.
_WANTS_MORE = ("var", "let", "const", "typeof", "new", "return", "in", "of", "instanceof", "void", "delete",
               "async", "function", "class", "throw", "await", "extends")
_CARRIES_ON = ("in", "of", "instanceof", "extends")


def _ends_at_line_break(js: str, this: Tuple[int, int, str], following: Tuple[int, int, str]) -> bool:
    """True when a statement without a ``;`` ends here (``var a = 1`` and then a new line)."""
    word, after = this[2], following[2]
    if "\n" not in js[this[1]:following[0]] or word in _WANTS_MORE or after in _CARRIES_ON:
        return False
    return (word[-1] in ")]}'\"`" or word[-1].isalnum() or word[-1] in "_$") and (after[0].isalnum() or after[0] in "_$")


def _statement_key(words: List[str]) -> str:
    if words[0] == "async" and len(words) > 2:
        words = words[1:]
    if words[0] in ("function", "class", "var", "let", "const") and len(words) > 1:
        return words[1]
    if words[:4] == ["socket", ".", "on", "("] and len(words) > 4:
        return "on:" + words[4].strip("'\"`")
    if len(words) > 1 and words[1] == "=":
        return "=" + words[0]
    return "#" + _mark(words)


def _mark(words: List[str]) -> str:
    code = _OWN_NAME_RE.sub(r"\1 ''", _LOG_NAME_RE.sub("'[]", " ".join(words)))
    return hashlib.sha1(code.encode("utf-8")).hexdigest()[:10]


def split_statements(js: str) -> List[Statement]:
    """The top-level statements of a script. ``ValueError`` when it can't be read safely."""
    tokens = _tokens(js)
    out: List[Statement] = []
    begin, first, depth = 0, 0, 0
    for at, (_start, end, word) in enumerate(tokens):
        if word in ("(", "[", "{"):
            depth += 1
        elif word in (")", "]", "}"):
            depth -= 1
            if depth < 0:
                raise ValueError("closes more than it opens")
        if depth:
            continue
        following = tokens[at + 1][2] if at + 1 < len(tokens) else ""
        is_block = tokens[first][2] in _BLOCK_WORDS
        if (word == ";" or (is_block and word == "}" and following not in _GOES_ON)
                or (not is_block and following and _ends_at_line_break(js, tokens[at], tokens[at + 1]))
                or (not is_block and not following)):
            words = [t[2] for t in tokens[first:at + 1]]
            if words != [";"]:
                out.append(Statement(_statement_key(words), js[begin:end], _mark(words)))
            begin, first = end, at + 1
    if depth or first < len(tokens):
        raise ValueError("ends in the middle of a statement")
    return out


def _css_mark(style: str) -> str:
    return "c" + hashlib.sha1("".join(style.split()).encode("utf-8")).hexdigest()[:9]


class _Shell(NamedTuple):
    helpers: Tuple[int, int]  # from the script's start to the data runtime
    lifecycle: Tuple[int, int]  # from the rules to the Advanced JS


def _find_shell(html: str) -> Optional[_Shell]:
    dom_end = html.find(_DOM_END)
    script = html.find("<script>", dom_end) if dom_end >= 0 else -1
    if script < 0:
        return None
    start = script + len("<script>")
    auto = html.find(_AUTO_BEGIN, start)
    runtime = html.find(_RUNTIME_BEGIN, start)
    end = runtime if 0 <= runtime < auto else auto
    auto_end = html.find(_AUTO_END, max(auto, 0))
    user = html.find(_USER_BEGIN, max(auto_end, 0))
    if min(auto, auto_end, user) < 0:
        return None
    return _Shell((start, end), (auto_end + len(_AUTO_END), user))


def _merge(old: str, new: str, known: frozenset) -> str:
    """Today's shell part ``new``, with what was written by hand in ``old``."""
    fresh = split_statements(new)
    keys = {s.key for s in fresh}
    edited: Dict[str, str] = {}
    added: List[str] = []
    for statement in split_statements(old):
        if statement.mark in known:
            continue
        if statement.key in keys:
            edited[statement.key] = statement.text
        else:
            added.append(statement.text)
    if not edited and not added:
        return new
    out = [edited.get(s.key, s.text) for s in fresh] + added
    tail = new[sum(len(s.text) for s in fresh):]
    return "".join(out) + tail


def current_boilerplate(alert_system: str) -> str:
    from ..path_utils import get_template_path

    name = "queue_alert.html" if alert_system == "queue" else "instant_alert.html"
    with open(os.path.join(get_template_path("_boilerplates"), name), encoding="utf-8") as fh:
        return fh.read()


def known_marks(html: str) -> set:
    """The fingerprints of everything in one boilerplate's shell."""
    html = html.replace("\r\n", "\n")
    shell = _find_shell(html)
    style = _SHELL_STYLE_RE.search(html)
    marks = {_css_mark(style.group(0))} if style else set()
    for start, end in shell or ():
        marks.update(s.mark for s in split_statements(html[start:end]))
    return marks


def upgrade_shell(html: str, alert_system: Optional[str]) -> str:
    """``html`` with today's shell for its alert system; unchanged when it isn't a shell we know."""
    if alert_system not in ("queue", "instant"):
        return html
    shell = _find_shell(html)
    name = _ROOT_NAME_RE.search(html)
    if shell is None or name is None:
        return html
    try:
        today = current_boilerplate(alert_system)
    except OSError:
        return html
    known = KNOWN | known_marks(today)
    today = today.replace("__TEMPLATE_NAME__", name.group(1))
    fresh = _find_shell(today)
    if fresh is None:
        return html
    try:
        parts = [
            _merge(html[old[0]:old[1]].replace("\r\n", "\n"), today[new[0]:new[1]], known)
            for old, new in zip(shell, fresh)
        ]
    except ValueError:
        return html  # edited by hand into something we can't read: leave it alone

    def in_kind(text: str, like: str) -> str:
        return text.replace("\n", "\r\n") if "\r\n" in like else text

    (a, b), (c, d) = shell
    out = html[:a] + in_kind(parts[0], html[a:b]) + html[b:c] + in_kind(parts[1], html[c:d]) + html[d:]

    header, style = _HEADER_RE.search(out), _SHELL_STYLE_RE.search(today)
    new_header = _HEADER_RE.search(today)
    if header and new_header:
        out = out[:header.start()] + in_kind(new_header.group(0), header.group(0)) + out[header.end():]
    old_style = _SHELL_STYLE_RE.search(out, 0, max(out.find(_STYLES_BEGIN), 0))
    if old_style and style and _css_mark(old_style.group(0)) in known:
        out = out[:old_style.start()] + in_kind(style.group(0), old_style.group(0)) + out[old_style.end():]
    return out
