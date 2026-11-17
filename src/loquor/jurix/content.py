"""Pure loader and lint for the JURIX drill content directory.

Files (UTF-8, tab-separated tables with a header row):
  talk.md, pitch_1min.md, pitch_3min.md, qa.md  scripts in the rehearsal format
  terms.tsv    term, category, note (note optional)
  numbers.tsv  display, spoken (spoken is authored, used as is)
  say.tsv      display, spoken: literal replacements that turn displayed text into spoken text
  lexicon.tsv  word, ARPAbet phones without stress digits (several rows = several variants,
               the first is the scored one)

Content problems never raise: they come back as `LintError`s and the rest still loads.

Decisions:
- A sentence of fewer than `MIN_SENTENCE_WORDS` display words ("Why?", "Not proven.") is
  merged into the next sentence of the same block, or the previous one when it is last, so
  no drill is a one-word clip. A block whose whole text is short stays one item.
- `id` hashes kind and spoken text, so an edited sentence is a new item, and identical
  spoken text under one kind (the same sentence in two scripts) shares an id on purpose:
  an attempt on one counts for the other.
- The 45-word limit counts tokens the way `lexicon.targets` does, i.e. what gets aligned.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from loquor.pronunciation.lexicon import PHONE_IDS, targets
from loquor.rehearsal.script import Script, ScriptError, parse_script

Kind = Literal["term", "number", "sentence"]
Lexicon = dict[str, list[list[str]]]
SayRows = Sequence[tuple[str, str]]

SCRIPT_FILES: dict[str, str] = {
    "talk": "talk.md",
    "pitch-1": "pitch_1min.md",
    "pitch-3": "pitch_3min.md",
    "qa": "qa.md",
}
# The scripts with a timed run-through (`loquor.jurix.rehearsal`); qa.md is drilled only.
REHEARSAL_SLUGS: tuple[str, ...] = ("talk", "pitch-1", "pitch-3")
MAX_SPOKEN_WORDS = 45  # keeps a clip well under the assessor's 30 s limit
MIN_SENTENCE_WORDS = 3
# Scorer phones with no symbol in the pinned CTC vocab (data/pronunciation-models/ctc/vocab.json):
# a word using one makes every clip containing it "unsupported by the alignment model".
UNALIGNED_PHONES = frozenset({"dr", "tr", "dz"})
_TRUNCATE = 60
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")


@dataclass(frozen=True)
class DrillItem:
    id: str
    kind: Kind
    source: str  # "terms", "numbers" or a script slug
    block_n: int | None
    block_title: str | None
    category: str | None  # terms only
    note: str | None  # terms only
    display: str
    spoken: str


@dataclass(frozen=True)
class LintError:
    kind: str
    file: str
    item: str  # the item display or the raw row, truncated
    tokens: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class JurixContent:
    items: list[DrillItem]
    scripts: dict[str, Script]
    lexicon: Lexicon
    say: list[tuple[str, str]]
    lint_errors: list[LintError] = field(default_factory=list)


def _truncate(text: str) -> str:
    return text if len(text) <= _TRUNCATE else text[: _TRUNCATE - 1] + "…"


def item_id(kind: str, spoken: str) -> str:
    return hashlib.sha1((kind + "\x00" + spoken).encode("utf-8")).hexdigest()[:12]


def _say_pattern(display: str) -> str:
    """A row whose display starts or ends with a word character matches only at a token
    boundary there, so `LLM` does not fire inside `LLMs` nor `F1` inside `F12`."""
    head = r"(?<!\w)" if re.match(r"\w", display[0]) else ""
    tail = r"(?!\w)" if re.match(r"\w", display[-1]) else ""
    return head + re.escape(display) + tail


def spoken_form(display: str, say: SayRows) -> str:
    """Apply the say rows in one pass, longest display first; a replacement is never
    re-scanned by another row. Case-sensitive. The first row wins for a repeated display."""
    replacements: dict[str, str] = {}
    for shown, spoken in say:
        replacements.setdefault(shown, spoken)
    if not replacements:
        return display
    ordered = sorted(replacements, key=len, reverse=True)
    pattern = re.compile("|".join(_say_pattern(d) for d in ordered))
    return pattern.sub(lambda m: replacements[m.group(0)], display)


def split_sentences(body: str) -> list[str]:
    pieces = [p for p in _SENTENCE_END.split(" ".join(body.split())) if p]
    merged: list[str] = []
    pending: list[str] = []
    for piece in pieces:
        pending.append(piece)
        text = " ".join(pending)
        if len(text.split()) >= MIN_SENTENCE_WORDS:
            merged.append(text)
            pending = []
    if pending:
        if merged:
            merged[-1] = " ".join([merged[-1], *pending])
        else:
            merged.append(" ".join(pending))
    return merged


def _read(path: Path, errors: list[LintError]) -> str | None:
    if not path.is_file():
        errors.append(LintError("missing_file", path.name, "", (), f"{path.name} is missing"))
        return None
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        errors.append(LintError("encoding", path.name, "", (), f"not UTF-8: {exc}"))
        return None


def _read_tsv(
    path: Path, header: Sequence[str], min_columns: int, errors: list[LintError],
) -> list[list[str]]:
    """Rows padded to the header width, stripped; blank lines skipped. Rows with too few or
    too many columns, or an empty required field, are reported and dropped."""
    text = _read(path, errors)
    if text is None:
        return []
    lines = text.splitlines()
    if not lines or lines[0].split("\t") != list(header):
        first = lines[0] if lines else ""
        errors.append(LintError("malformed_header", path.name, _truncate(first), (),
                                "expected header: " + "\\t".join(header)))
        return []
    rows: list[list[str]] = []
    for line in lines[1:]:
        if not line.strip():
            continue
        fields = [f.strip() for f in line.split("\t")]
        if not min_columns <= len(fields) <= len(header) or not all(fields[:min_columns]):
            errors.append(LintError(
                "malformed_row", path.name, _truncate(line), (),
                f"expected {min_columns} to {len(header)} tab-separated fields,"
                f" the first {min_columns} non-empty"))
            continue
        rows.append(fields + [""] * (len(header) - len(fields)))
    return rows


def load_lexicon(path: Path) -> tuple[Lexicon, list[LintError]]:
    """The supplemental lexicon in the shape `lexicon.targets(extra=)` takes. A row with a
    phone outside `PHONE_IDS` is dropped; one with an unaligned phone is kept and reported."""
    errors: list[LintError] = []
    lexicon: Lexicon = {}
    for word, arpabet in _read_tsv(path, ("word", "arpabet"), 2, errors):
        phones = [p.lower() for p in arpabet.split()]
        unknown = tuple(p for p in phones if p not in PHONE_IDS)
        if unknown:
            errors.append(LintError("unknown_phone", path.name, _truncate(word), unknown,
                                    "phones not in the scorer's phone set"))
            continue
        unaligned = tuple(p for p in phones if p in UNALIGNED_PHONES)
        if unaligned:
            errors.append(LintError("unaligned_phone", path.name, _truncate(word), unaligned,
                                    "phones the alignment model cannot place"))
        lexicon.setdefault(word.lower(), []).append(phones)
    return lexicon, errors


def _lint_item(item: DrillItem, file: str, lexicon: Lexicon) -> list[LintError]:
    errors: list[LintError] = []
    shown = _truncate(item.display)
    words = targets(item.spoken, extra=lexicon)
    if not words:
        errors.append(LintError("empty", file, shown, (), "spoken form has no words"))
    unresolved = tuple(w.word for w in words if not w.variants)
    if unresolved:
        errors.append(LintError("unresolved", file, shown, unresolved,
                                "not in CMUdict or lexicon.tsv"))
    if len(words) > MAX_SPOKEN_WORDS:
        errors.append(LintError("too_long", file, shown, (),
                                f"{len(words)} words, more than {MAX_SPOKEN_WORDS}"))
    digits = tuple(t for t in item.spoken.split() if re.search(r"\d", t))
    if digits:
        errors.append(LintError("digit", file, shown, digits,
                                "spoken form contains digits; add a say.tsv row"))
    return errors


def load_content(directory: Path) -> JurixContent:
    if not directory.is_dir():
        error = LintError("missing_directory", str(directory), "", (),
                          f"content directory not found: {directory}")
        return JurixContent([], {}, {}, [], [error])

    errors: list[LintError] = []
    term_rows = _read_tsv(directory / "terms.tsv", ("term", "category", "note"), 2, errors)
    number_rows = _read_tsv(directory / "numbers.tsv", ("display", "spoken"), 2, errors)
    say = [(d, s) for d, s in _read_tsv(directory / "say.tsv", ("display", "spoken"), 2, errors)]
    lexicon, lexicon_errors = load_lexicon(directory / "lexicon.tsv")
    errors.extend(lexicon_errors)

    items: list[tuple[DrillItem, str]] = []
    for term, category, note in term_rows:
        spoken = spoken_form(term, say)
        items.append((DrillItem(item_id("term", spoken), "term", "terms", None, None,
                                category, note or None, term, spoken), "terms.tsv"))
    for display, spoken in number_rows:
        items.append((DrillItem(item_id("number", spoken), "number", "numbers", None, None,
                                None, None, display, spoken), "numbers.tsv"))

    scripts: dict[str, Script] = {}
    for slug, filename in SCRIPT_FILES.items():
        text = _read(directory / filename, errors)
        if text is None:
            continue
        try:
            script = parse_script(text)
        except ScriptError as exc:
            errors.append(LintError("script", filename, "", (), str(exc)))
            continue
        scripts[slug] = script
        for slide in script.slides:
            for sentence in split_sentences(slide.text):
                spoken = spoken_form(sentence, say)
                items.append((DrillItem(item_id("sentence", spoken), "sentence", slug, slide.n,
                                        slide.title, None, None, sentence, spoken), filename))

    for item, file in items:
        errors.extend(_lint_item(item, file, lexicon))
    return JurixContent([item for item, _ in items], scripts, lexicon, say, errors)
