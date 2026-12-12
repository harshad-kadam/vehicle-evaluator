from __future__ import annotations

import io
import wave
from typing import Any, Dict, Optional, Tuple

import numpy as np


def analyze_audio_wav_bytes(wav_bytes: bytes) -> Tuple[bool, float, float, str]:
    """Analyze a PCM WAV clip for abnormal metallic engine knock or rattle."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            n_frames = wf.getnframes()
            raw = wf.readframes(min(n_frames, wf.getframerate() * 12))
    except Exception:
        return False, 0.0, 0.0, "Not checked"

    if not raw or sampwidth not in (1, 2):
        return False, 0.0, 0.0, "Not checked"

    if sampwidth == 2:
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0

    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)
    if samples.size < 128:
        return False, 0.0, 0.0, "Not checked"

    rms = float(np.sqrt(np.mean(samples ** 2))) + 1e-6
    peak = float(np.max(np.abs(samples)))
    crest = peak / rms

    spectrum = np.abs(np.fft.rfft(samples))
    total_energy = float(np.sum(spectrum)) + 1e-6
    hf_energy = float(np.sum(spectrum[len(spectrum) // 2 :]))
    hf_ratio = hf_energy / total_energy

    if crest >= 5.8 and peak >= 0.45 and rms >= 0.06:
        return True, crest, hf_ratio, "knock_suspected"
    if hf_ratio >= 0.42 and rms >= 0.06:
        return True, crest, hf_ratio, "rattle_suspected"
    return True, crest, hf_ratio, "steady"


def interpret_audio_metrics(audio_metrics: Optional[Dict[str, Any]]) -> Tuple[bool, bool, bool, str]:
    """Normalize client-side WebAudio or WAV metrics into inspection status flags."""
    if not audio_metrics:
        return False, False, False, "Not checked"

    audio_checked = bool(audio_metrics.get("checked", False))
    crest = float(audio_metrics.get("crest_factor", 0.0))
    hf_ratio = float(audio_metrics.get("high_freq_ratio", 0.0))
    rms = float(audio_metrics.get("rms", 0.0))
    status_flag = audio_metrics.get("status", "")

    if status_flag == "knock_suspected" or (crest >= 5.8 and rms >= 0.06):
        return audio_checked, True, False, "Knock / thumping sound detected"
    if status_flag == "rattle_suspected" or (hf_ratio >= 0.42 and rms >= 0.06):
        return audio_checked, False, True, "Metallic chain / valve rattle detected"
    if audio_checked:
        return True, False, False, "Normal steady engine/motor sound"
    return False, False, False, "Not checked"
