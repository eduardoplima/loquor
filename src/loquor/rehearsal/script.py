"""Pure parser for a Markdown speaking script with one block per slide."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace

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
    return _strip_body("\n".join(lines))


def _strip_body(text: str) -> str:
    body = text.strip()
    if body.startswith('"'):
        body = body[1:]
    if body.endswith('"'):
        body = body[:-1]
    return _BLANKS.sub("\n\n", body.strip())


def normalize_text(text: str) -> str:
    """The body rules the parser applies, for text typed in the app. A line that would
    start a new block when the script is rendered back is refused."""
    for line in text.splitlines():
        if line.startswith("## ") or line.strip() == "---":
            raise ScriptError("o texto não pode ter linha começando com '## ' nem uma linha '---'")
    return _strip_body(text)


def apply_texts(script: Script, texts: Mapping[int, str]) -> Script:
    known = {s.n for s in script.slides}
    unknown = sorted(set(texts) - known)
    if unknown:
        raise ScriptError(f"slide inexistente no roteiro: S{unknown[0]}")
    slides = [
        replace(s, text=texts[s.n], word_count=len(texts[s.n].split())) if s.n in texts else s
        for s in script.slides
    ]
    return replace(script, slides=slides)


def render_script(markdown: str, texts: Mapping[int, str]) -> str:
    """The seed markdown with the bodies of the slides in `texts` replaced; every other
    line is kept byte for byte."""
    out: list[str] = []
    seen: set[int] = set()
    skipping = False
    for line in markdown.splitlines(keepends=True):
        match = _HEADER.match(line.rstrip("\r\n"))
        if match:
            n = int(match.group(1))
            out.append(line)
            skipping = n in texts
            if skipping:
                seen.add(n)
                out.append(texts[n] + "\n\n")
        elif skipping and not (line.startswith("## ") or line.strip() == "---"):
            continue
        else:
            skipping = False
            out.append(line)
    missing = sorted(set(texts) - seen)
    if missing:
        raise ScriptError(f"slide inexistente no roteiro: S{missing[0]}")
    return "".join(out)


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


def only_slide(script: Script, n: int) -> Script:
    """The script cut down to slide `n`, for a single-slide take: its own target time and no
    checkpoints, since a checkpoint is a clock reading within a whole run."""
    slide = next((s for s in script.slides if s.n == n), None)
    if slide is None:
        raise ScriptError(f"slide inexistente no roteiro: S{n}")
    return replace(script, slides=[slide], checkpoints=[], total_target_s=slide.target_s)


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
