"""Acoustic syllable nuclei detection (no ASR involved).

Vendored adaptation of the Praat Script Syllable Nuclei algorithm:
  Copyright (C) 2008 Nivja de Jong and Ton Wempe (GPL v3+),
  modified 2010 by Hugo Quené, Ingrid Persoon & Nivja de Jong,
  Python/parselmouth port 2019 by David Feinberg (drfeinberg/PraatScripts).
  Reference: de Jong & Wempe (2009), Behavior Research Methods 41(2), 385-390.

Adapted here to return nucleus times only; rates are computed by the pure metrics
layer from our own VAD intervals. Algorithm parameters follow the published defaults
for clean recordings.
"""

import math
from pathlib import Path

import parselmouth
from parselmouth.praat import call

SILENCE_DB = -25.0  # threshold below the .99-quantile intensity peak
MIN_DIP_DB = 2.0  # minimum intensity dip between successive peaks
MIN_PAUSE_S = 0.3  # minimum silence for the intensity-based textgrid


def detect_syllable_nuclei(wav_path: Path) -> list[int]:
    """Times (ms) of detected syllable nuclei: intensity peaks that are voiced."""
    sound = parselmouth.Sound(str(wav_path))
    intensity = sound.to_intensity(50)

    min_intensity = call(intensity, "Get minimum", 0, 0, "Parabolic")
    max_99_intensity = call(intensity, "Get quantile", 0, 0, 0.99)
    max_intensity = call(intensity, "Get maximum", 0, 0, "Parabolic")

    # Degenerate audio (near-constant intensity, e.g. a bare tone or silence) has no
    # syllable structure; bail out before Praat's silence detection warns about it.
    if max_intensity - min_intensity < 1.0:
        return []

    # Threshold relative to the almost-maximum; never below the recording's floor.
    threshold = max(max_99_intensity + SILENCE_DB, min_intensity)
    silence_threshold_rel = SILENCE_DB - (max_intensity - max_99_intensity)

    textgrid = call(
        intensity,
        "To TextGrid (silences)",
        silence_threshold_rel,
        MIN_PAUSE_S,
        0.1,
        "silent",
        "sounding",
    )

    intensity_matrix = call(intensity, "Down to Matrix")
    intensity_sound = call(intensity_matrix, "To Sound (slice)", 1)
    point_process = call(
        intensity_sound, "To PointProcess (extrema)", "Left", "yes", "no", "Sinc70"
    )

    n_peaks = call(point_process, "Get number of points")
    peak_times = [call(point_process, "Get time from index", i + 1) for i in range(n_peaks)]
    peaks = [
        (t, call(intensity_sound, "Get value at time", t, "Cubic"))
        for t in peak_times
    ]
    peaks = [(t, v) for t, v in peaks if v > threshold]

    # Keep peaks preceded by a sufficient intensity dip (else it is the same syllable).
    valid_times: list[float] = []
    for i in range(len(peaks) - 1):
        current_time, current_int = peaks[i]
        dip = call(intensity, "Get minimum", current_time, peaks[i + 1][0], "None")
        if abs(current_int - dip) > MIN_DIP_DB:
            valid_times.append(current_time)

    # Keep only voiced peaks inside "sounding" regions.
    pitch = sound.to_pitch_ac(0.02, 30, 4, False, 0.03, 0.25, 0.01, 0.35, 0.25, 450)
    # Intensity analysis starts later than t=0; rescale to the sound's timeline.
    time_correction = sound.get_total_duration() / call(
        intensity_sound, "Get total duration"
    )

    nuclei_ms: list[int] = []
    for t in valid_times:
        interval = call(textgrid, "Get interval at time", 1, t)
        label = call(textgrid, "Get label of interval", 1, interval)
        if label == "sounding" and not math.isnan(pitch.get_value_at_time(t)):
            nuclei_ms.append(round(t * time_correction * 1000))
    return sorted(nuclei_ms)
