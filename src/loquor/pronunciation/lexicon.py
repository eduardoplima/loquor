"""CMU dictionary targets, retaining occurrence identity and explicit unsupported words."""

import re
from dataclasses import dataclass

import pronouncing

# Phone order is part of the published scoring checkpoint's embedding contract.
# Source: Jianshu001/wavlm-phoneme-scorer, pinned in assets.py (MIT model card).
IPA: dict[str, list[str]] = {
    "aa": ["ɑː", "ɑ", "ɒ", "a"], "ae": ["æ"], "ah": ["ʌ", "ə", "ɐ"],
    "ao": ["ɔː", "ɔ", "ɒ"], "aw": ["aʊ"], "ax": ["ə", "ɐ", "ʌ"], "ay": ["aɪ"],
    "b": ["b"], "ch": ["tʃ"], "d": ["d"], "dh": ["ð"],
    "eh": ["ɛ", "e"], "er": ["ɜː", "ɝ", "ɚ", "ɜ"], "ey": ["eɪ"],
    "f": ["f"], "g": ["ɡ", "g"], "hh": ["h"], "ih": ["ɪ", "ᵻ"], "iy": ["iː", "i"],
    "ir": ["ɪɹ"], "jh": ["dʒ"], "k": ["k"], "l": ["l"], "m": ["m"], "n": ["n"],
    "ng": ["ŋ"], "ow": ["oʊ", "o", "əʊ"], "oy": ["ɔɪ"], "p": ["p"],
    "r": ["ɹ", "r"], "s": ["s"], "sh": ["ʃ"], "t": ["t"], "th": ["θ"],
    "uh": ["ʊ"], "uw": ["uː", "u"], "ur": ["ʊɹ"], "v": ["v"], "w": ["w"],
    "y": ["j"], "z": ["z"], "zh": ["ʒ"], "ar": ["ɑːɹ"], "oo": ["ʊ", "uː"],
    "dr": ["dɹ"], "tr": ["tɹ"], "ts": ["ts"], "dz": ["dz"],
}
PHONE_IDS = {phone: i for i, phone in enumerate(sorted(IPA))}


@dataclass(frozen=True)
class TargetWord:
    word: str
    variants: list[list[str]]
    filler: bool


def targets(transcript: str) -> list[TargetWord]:
    result = []
    # Keep bracketed ASR fillers, contractions, repeated words and unsupported numbers.
    for word in re.findall(r"\[[A-Za-z]+\]|[\w]+(?:['’][\w]+)*", transcript):
        normalized = word.strip("[]").replace("’", "'").lower()
        filler = normalized in {"um", "uh", "erm", "er"}
        pronunciations = pronouncing.phones_for_word(normalized)
        if filler and not pronunciations:
            pronunciations = ["AH M" if normalized in {"um", "erm"} else "AH"]
        variants = []
        for pronunciation in pronunciations:
            phones = [re.sub(r"\d", "", p).lower() for p in pronunciation.split()]
            if phones not in variants and all(p in PHONE_IDS for p in phones):
                variants.append(phones)
        result.append(TargetWord(word, variants, filler))
    return result
