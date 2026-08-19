from dataclasses import dataclass, field
from typing import Any

# Processing that corrupts pause/intensity analysis; all must be off (CLAUDE.md trap #6).
_MUST_BE_DISABLED = ("echoCancellation", "noiseSuppression", "autoGainControl")


@dataclass(frozen=True)
class CaptureVerification:
    ok: bool
    problems: list[str] = field(default_factory=list)


def verify_capture_settings(settings: dict[str, Any]) -> CaptureVerification:
    """Judge the MediaTrackSettings the browser reported after constraint negotiation.

    Absence of a setting is a failure, not a pass: Safari omits some keys, and an
    unreported value means the constraint cannot be confirmed as honoured.
    """
    problems: list[str] = []
    for key in _MUST_BE_DISABLED:
        if key not in settings:
            problems.append(f"{key} not reported by browser; cannot confirm it is disabled")
        elif settings[key] is not False:
            problems.append(f"{key} is enabled; audio is processed and pause metrics unreliable")
    return CaptureVerification(ok=not problems, problems=problems)
