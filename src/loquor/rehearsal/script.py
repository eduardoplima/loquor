"""Pure parser for a Markdown speaking script with one block per slide."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

_HEADER = re.compile(r"^## S(\d+) — (.+?) · ⏱ (\d+):(\d\d)\s*$")
_CHECKPOINT = re.compile(r"S(\d+) ≈ (\d+):(\d\d)")
_BLANKS = re.compile(r"\n{3,}")


class ScriptError(ValueError):
    pass


@dataclass(frozen=True)
class ScriptSlide:
    n: int
    title: str
    target_s: int
    text: str
    word_count: int


@dataclass(frozen=True)
class Checkpoint:
    slide_n: int
    at_s: int


@dataclass(frozen=True)
class Script:
    title: str
    slides: list[ScriptSlide]
    checkpoints: list[Checkpoint]
    total_target_s: int


def _clean_body(lines: list[str]) -> str:
    body = "\n".join(lines).strip()
    if body.startswith('"'):
        body = body[1:]
    if body.endswith('"'):
        body = body[:-1]
    return _BLANKS.sub("\n\n", body.strip())


def parse_script(text: str) -> Script:
    preamble: list[str] = []
    blocks: list[tuple[re.Match[str], list[str]]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        match = _HEADER.match(line)
        if match:
            current = []
            blocks.append((match, current))
        elif line.startswith("## ") or line.strip() == "---":
            current = None
        elif current is not None:
            current.append(line)
        elif not blocks:
            preamble.append(line)
    if not blocks:
        raise ScriptError("no slide blocks found (expected '## S<n> — <title> · ⏱ m:ss')")

    slides: list[ScriptSlide] = []
    for match, lines in blocks:
        body = _clean_body(lines)
        slides.append(
            ScriptSlide(
                n=int(match.group(1)),
                title=match.group(2),
                target_s=int(match.group(3)) * 60 + int(match.group(4)),
                text=body,
                word_count=len(body.split()),
            )
        )
    head = "\n".join(preamble)
    title = next((ln[2:].strip() for ln in preamble if ln.startswith("# ")), "")
    checkpoints = [
        Checkpoint(int(m.group(1)), int(m.group(2)) * 60 + int(m.group(3)))
        for m in _CHECKPOINT.finditer(head)
    ]
    _validate(slides, checkpoints)
    return Script(title, slides, checkpoints, sum(s.target_s for s in slides))


def _validate(slides: list[ScriptSlide], checkpoints: list[Checkpoint]) -> None:
    """Segments are stored by slide number and the client counts slides 1..N: any other
    numbering would file each recording under the wrong block."""
    for expected, slide in enumerate(slides, start=1):
        if slide.n != expected:
            raise ScriptError(
                f"os slides devem ser numerados S1, S2, … em ordem: esperado S{expected},"
                f" encontrado S{slide.n}"
            )
        if slide.target_s <= 0:
            raise ScriptError(f"S{slide.n} tem tempo planejado zero")
    for cp in checkpoints:
        if not 1 <= cp.slide_n <= len(slides):
            raise ScriptError(
                f"checkpoint em S{cp.slide_n}, mas o roteiro tem {len(slides)} slides"
            )


def script_to_json(script: Script) -> str:
    return json.dumps(asdict(script), ensure_ascii=False)


def script_from_json(text: str) -> Script:
    d = json.loads(text)
    return Script(
        title=d["title"],
        slides=[ScriptSlide(**s) for s in d["slides"]],
        checkpoints=[Checkpoint(**c) for c in d["checkpoints"]],
        total_target_s=d["total_target_s"],
    )
