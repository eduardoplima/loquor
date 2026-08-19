"""Server-side verification that getUserMedia constraints were honoured (trap #6)."""

from loquor.audio.capture import verify_capture_settings


def test_all_processing_disabled_is_ok() -> None:
    result = verify_capture_settings(
        {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}
    )
    assert result.ok
    assert result.problems == []


def test_agc_enabled_is_flagged() -> None:
    result = verify_capture_settings(
        {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": True}
    )
    assert not result.ok
    assert any("autoGainControl" in p for p in result.problems)


def test_all_enabled_flags_each_one() -> None:
    result = verify_capture_settings(
        {"echoCancellation": True, "noiseSuppression": True, "autoGainControl": True}
    )
    assert not result.ok
    assert len(result.problems) == 3


def test_missing_setting_is_flagged_as_unverifiable() -> None:
    # Safari may not report autoGainControl at all; absence is not a pass.
    result = verify_capture_settings({"echoCancellation": False, "noiseSuppression": False})
    assert not result.ok
    assert any("autoGainControl" in p and "not reported" in p for p in result.problems)
