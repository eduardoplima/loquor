"""Shared transcript token normalization."""

import re


def french_words(transcript: str) -> list[str]:
    """Rejoin ASR elisions without merging ordinary words or repeated fragments."""
    transcript = re.sub(r"(?<=\w)\s*(['’])\s*(?=\w)", r"\1", transcript)
    # ASR sometimes marks an elided prefix as a cut-off word (m- entendez).
    # Only repair known prefixes before vowel/h words; m- m- stays a fragment.
    transcript = re.sub(
        r"\b([cdjlmnst]|qu)-\s+(?=[aeiouyhàâäéèêëîïôöùûüœæ])",
        r"\1'", transcript, flags=re.IGNORECASE,
    )
    return re.findall(r"\[[\w]+\]|[\w]+(?:['’\-][\w]+)*-?", transcript)



def assessment_words(text: str, language: str) -> list[str]:
    if language == "fr":
        return french_words(text)
    return re.findall(r"\[[A-Za-z]+\]|[\w]+(?:['’][\w]+)*", text)
