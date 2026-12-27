"""Run the original C++11 FINAL core in a fresh process for each release.

Falls back to a pure Python implementation (backend/final4_python.py) when no
runnable native binary exists. This is required on clean Windows installs that
lack a host C++ compiler and cannot run `python -m ziglang` through a packaged
PyInstaller sys.executable.
"""
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "native/final4"
BUILD = ROOT / "build/final4"
BUILD_LOCK = Lock()
METHOD = "direct_magnetic"
DISTANCE = "calibrated_displacement"

# Pure Python fallback (exact parity target with C++11 core)
try:
    from . import final4_python as _final4_python  # type: ignore
except Exception:  # pragma: no cover - fallback only
    _final4_python = None

# Values come from VF::Flag. Keep every bit and explain independently.
FLAGS = {
    1: ("BAD_INPUT", "Check the sample count, device timestamps and achieved rate."),
    2: ("FIELD_FAULT", "Strong field, overflow or an abrupt jump. Check the gap over the full travel."),
    4: ("NO_MOTION", "No sustained usable motion was detected."),
    8: ("OTHER_MOTION", "A separate episode, excess excursion or re-excitation was detected."),
    16: ("GEOMETRY", "Axes disagree or required numerous repairs. Check rotation and side swing."),
    32: ("SHORT", "Too few confirmed turns for a repeated oscillation period."),
    64: ("NO_HOLD", "The initial held plateau was not observed. Held-release features are unavailable."),
    128: ("NO_TAIL", "The recording did not demonstrate a quiet resting tail."),
    256: ("TIMING", "Timing is provisional. Too few consistent periods were observed."),
    512: ("MODEL_UNCERTAIN", "The motion does not identify a unique screened model."),
    1024: ("WINDOW", "The fitted decay changes with the analysis endpoints."),
    2048: ("MAP_FAULT", "The spatial map or its coverage is invalid."),
    4096: ("SAMPLE_GAP", "A sampling gap affects the relevant interval."),
    8192: ("AMPLITUDE", "The mapped release differs from the requested displacement."),
    16384: ("NO_DECAY", "There is no clean positive decay."),
    32768: ("BASELINE_DRIFT", "The resting baseline changed during the tail."),
    65536: ("LATE_START", "The first motion began too late in the capture."),
}


@lru_cache(maxsize=1)
def executable():
    source = NATIVE / "analyze.cpp"
    digest = hashlib.sha256()
    for path in [source, *sorted((NATIVE / "upstream").glob("*.h"))]:
        digest.update(path.read_bytes())
    suffix = ".exe" if os.name == "nt" else ""
    target = BUILD / (platform.machine() + "-" + digest.hexdigest()[:20] + suffix)
    with BUILD_LOCK:
        usable = False
        if target.is_file():
            try:
                with open(target, "rb") as probe:
                    probe.read(16)
                usable = True
            except OSError:
                usable = False
        if usable:
            return target
        # No usable cached binary: try to compile (dev-only fallback).
        compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        command = [compiler] if compiler else [sys.executable, "-m", "ziglang", "c++"]
        BUILD.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=BUILD) as work:
            binary = Path(work) / ("analyze" + suffix)
            env = dict(os.environ, TMP=work, TEMP=work, ZIG_GLOBAL_CACHE_DIR=str(ROOT / "build/zig-cache"))
            build = subprocess.run([*command, "-std=c++11", "-O2", str(source), "-o", str(binary)],
                                   cwd=work, env=env, capture_output=True, text=True)
            if build.returncode:
                return None  # No compiler available: caller uses Python fallback
            if binary.is_file():
                try:
                    with open(binary, "rb") as probe:
                        probe.read(16)
                except OSError:
                    return None
                return binary
        return None


def analyze(rows, reference=None):
    """Rows are measured elapsed milliseconds, signed int16 XYZ and the QMC register."""
    if not 50 <= len(rows) <= 1700:
        raise ValueError("FINAL 4.0 requires 50–1700 samples from one release.")
    ranges = [(0, 2**32 - 1), *[(-32768, 32767)] * 3, (0, 255)]
    for row in rows:
        if len(row) != 5 or any(type(v) is not int or not low <= v <= high
                                for v, (low, high) in zip(row, ranges)):
            raise ValueError("Invalid magnetic sample or sensor status.")
    if reference is not None and (len(reference) != 3 or not all(math.isfinite(x) for x in reference)):
        raise ValueError("Invalid equilibrium reference.")

    # Prefer the pure Python implementation (no host compiler required on clean
    # Windows installs). Native C++ path remains as a dev-only fallback when a
    # compiled binary is runnable.
    if _final4_python is not None:
        result = _final4_python.analyze(rows, reference)
    else:
        bin_path = executable()
        if bin_path is None:
            raise OSError("FINAL 4.0 analysis unavailable: no native binary and no Python fallback.")
        header = f"{len(rows)} {int(reference is not None)}"
        lines = [header, *([] if reference is None else [" ".join(map(str, reference))])]
        lines.extend(" ".join(map(str, row)) for row in rows)
        try:
            response = subprocess.run([str(bin_path)], input="\n".join(lines), capture_output=True,
                                      text=True, timeout=30, check=True)
        except (subprocess.SubprocessError, ValueError) as exc:
            raise OSError("The FINAL 4.0 analysis did not complete.") from exc
        result = json.loads(response.stdout)

    result["quality_flags"] = {name: reason for bit, (name, reason) in FLAGS.items() if result["flags"] & bit}
    result["waveform_columns"] = ["t_s_from_first_sample", "signed_counts", "smoothed_counts", "in_first_episode"]
    result["amplitude_columns"] = ["t_s_from_first_sample", "local_amplitude_counts"]
    result["turn_columns"] = ["t_s_from_first_sample", "signed_counts", "sign"]
    return result
