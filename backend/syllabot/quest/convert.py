"""Turn the standalone quest page's question file into a backend question bank.

The standalone quest page (the one built before quest mode moved into Syllabot) keeps its
questions in a JavaScript file:

    window.QUEST_LEVELS = [
      { id: "L1", kind: "level", title: "变换入门", en: "Intro to transformations", src: "Lec 1",
        qs: [
          { type: "mc", q: "...", choices: ["...", "..."], answer: 1, exp: "...", src: "Lec 1 · ..." },
          { type: "num", q: "...", answer: 15.79, tol: 0.15, exp: "...", src: "..." } ] },
      ...
    ];

`load_bank_file()` reads either that file (.js) or a bank in the backend schema (.json, see
bank.py), so `python -m syllabot quest-upload` takes both. Nothing here runs the JavaScript:
the array is read by a small parser for JSON-like object literals (bare keys, single or double
quotes, // and /* */ comments, trailing commas).

The page's `src` strings ("Lec 1 · Interpreting transformations") have no page numbers, so they
are added to the explanation as text instead of becoming citations.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from syllabot.quest.bank import BankError, QuestionBank


class _Parser:
    def __init__(self, text: str, pos: int = 0):
        self.s = text
        self.i = pos

    def error(self, msg: str) -> BankError:
        line = self.s.count("\n", 0, self.i) + 1
        return BankError(f"question file, line {line}: {msg}")

    def skip(self) -> None:
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c.isspace():
                self.i += 1
            elif s.startswith("//", self.i):
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end + 1
            elif s.startswith("/*", self.i):
                end = s.find("*/", self.i + 2)
                if end < 0:
                    raise self.error("unclosed /* comment")
                self.i = end + 2
            else:
                return

    def peek(self) -> str:
        self.skip()
        return self.s[self.i] if self.i < len(self.s) else ""

    def expect(self, ch: str) -> None:
        if self.peek() != ch:
            raise self.error(f"expected {ch!r}, found {self.peek() or 'end of file'!r}")
        self.i += 1

    def value(self):
        c = self.peek()
        if c == "{":
            return self.obj()
        if c == "[":
            return self.arr()
        if c in "\"'":
            return self.string()
        m = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?").match(self.s, self.i)
        if m:
            self.i = m.end()
            text = m.group()
            return float(text) if any(ch in text for ch in ".eE") else int(text)
        for word, val in (("true", True), ("false", False), ("null", None)):
            if self.s.startswith(word, self.i):
                self.i += len(word)
                return val
        raise self.error(f"unexpected {c or 'end of file'!r}")

    def string(self) -> str:
        quote = self.s[self.i]
        self.i += 1
        out = []
        escapes = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == quote:
                self.i += 1
                return "".join(out)
            if c == "\n":
                raise self.error("line break inside a string")
            if c == "\\":
                nxt = self.s[self.i + 1 : self.i + 2]
                if nxt == "u":
                    hexdigits = self.s[self.i + 2 : self.i + 6]
                    if not re.fullmatch(r"[0-9a-fA-F]{4}", hexdigits):
                        raise self.error("bad \\u escape")
                    out.append(chr(int(hexdigits, 16)))
                    self.i += 6
                    continue
                if nxt == "\n":       # line continuation
                    self.i += 2
                    continue
                out.append(escapes.get(nxt, nxt))
                self.i += 2
                continue
            out.append(c)
            self.i += 1
        raise self.error("unclosed string")

    def key(self) -> str:
        c = self.peek()
        if c in "\"'":
            return self.string()
        m = re.compile(r"[A-Za-z_$][\w$]*").match(self.s, self.i)
        if not m:
            raise self.error(f"expected a key, found {c or 'end of file'!r}")
        self.i = m.end()
        return m.group()

    def obj(self) -> dict:
        self.expect("{")
        out = {}
        while self.peek() != "}":
            k = self.key()
            self.expect(":")
            out[k] = self.value()
            if self.peek() == ",":
                self.i += 1
            elif self.peek() != "}":
                raise self.error("expected ',' or '}'")
        self.i += 1
        return out

    def arr(self) -> list:
        self.expect("[")
        out = []
        while self.peek() != "]":
            out.append(self.value())
            if self.peek() == ",":
                self.i += 1
            elif self.peek() != "]":
                raise self.error("expected ',' or ']'")
        self.i += 1
        return out


def parse_quest_page(text: str) -> list[dict]:
    """The QUEST_LEVELS array from the quest page's question file, as plain Python data."""
    m = re.search(r"QUEST_LEVELS\s*=", text)
    if not m:
        raise BankError("no `QUEST_LEVELS = [...]` in this file; is it the quest page's questions.js?")
    levels = _Parser(text, m.end()).value()
    if not isinstance(levels, list):
        raise BankError("QUEST_LEVELS should be a list of levels")
    return levels


def _title(lv: dict) -> str:
    title, en = str(lv.get("title", "")).strip(), str(lv.get("en", "")).strip()
    if title and en and en.lower() != title.lower():
        return f"{title} · {en}"
    return title or en or str(lv.get("id", ""))


def bank_from_quest_page(levels: list[dict], course: str = "") -> QuestionBank:
    """Map the page's levels to the backend schema (ids L1-0, L1-1, ... like the page uses)."""
    out = []
    for n, lv in enumerate(levels):
        if not isinstance(lv, dict) or "id" not in lv:
            raise BankError(f"level #{n + 1}: needs an id")
        questions = []
        for i, q in enumerate(lv.get("qs", [])):
            explanation = str(q.get("exp", "")).strip()
            if q.get("src"):
                explanation = f"{explanation}\n来源：{q['src']}".strip()
            item = {
                "id": f"{lv['id']}-{i}",
                "type": q.get("type"),
                "prompt": q.get("q", ""),
                "answer": q.get("answer"),
                "explanation": explanation,
            }
            if q.get("type") == "mc":
                item["choices"] = q.get("choices", [])
            if "tol" in q:
                item["tol"] = q["tol"]
            questions.append(item)
        out.append({"id": lv["id"], "title": _title(lv), "kind": lv.get("kind", "level"), "questions": questions})
    try:
        return QuestionBank.from_dict({"course": course, "levels": out})
    except (KeyError, TypeError, ValueError) as e:
        raise BankError(str(e)) from e


_COURSE_RE = re.compile(r"^\s*//\s*(.+?)\s+question bank\b", re.IGNORECASE | re.MULTILINE)


def load_bank_file(path: Path, course: str | None = None) -> QuestionBank:
    """A bank from a .json file (backend schema) or the quest page's .js file. Validated."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".js":
        if course is None:
            m = _COURSE_RE.search(text[:2000])
            course = m.group(1) if m else ""
        return bank_from_quest_page(parse_quest_page(text), course=course)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise BankError(f"{path.name} is not valid JSON: {e}") from e
    bank = QuestionBank.from_dict(data)
    if course is not None:
        bank.course = course
    return bank
