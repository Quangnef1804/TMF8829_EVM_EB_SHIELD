"""Analyze host cadence, sensor counter gaps, and received driver record sizes."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray


def capture_cadence(data, frames: int, indices: NDArray[np.int64]):
    interval_ms = np.full(indices.size, np.nan)
    decode_ms = np.full(indices.size, np.nan)
    actual_fps = np.nan
    clock = data.get("received_monotonic_ns")
    if clock is None:
        clock = data.get("received_unix_ns")
    if clock is not None and clock.shape == (frames,) and indices.size > 1:
        stamps = clock[indices]
        if np.issubdtype(stamps.dtype, np.integer):
            stamps = stamps.astype(np.int64)
        elapsed = np.diff(stamps)
        accepted = np.isfinite(stamps[:-1]) & np.isfinite(stamps[1:]) & (elapsed > 0)
        interval_ms[1:] = np.where(accepted, elapsed / 1e6, np.nan)
        if accepted.all():
            actual_fps = float(1000 * elapsed.size / interval_ms[1:].sum())
    duration = data.get("decode_duration_ns")
    if duration is not None and duration.shape == (frames,):
        values = duration[indices]
        decode_ms = np.where(np.isfinite(values) & (values >= 0), values / 1e6, np.nan)
    return interval_ms, decode_ms, actual_fps


def estimate_missing_measurements(data, frames: int, rows: int, indices: NDArray[np.int64]) -> int | None:
    """Use a complete, consistent group of sensor records as one measurement."""
    if indices.size < 2:
        return None
    histograms = data.get("histogram_frame_numbers")
    ends = data.get("result_frame_number")
    parts = data.get("result_frame_numbers")
    expected_parts = 1 if rows <= 16 else 2
    if (ends is None or ends.shape != (frames,) or histograms is None
            or histograms.ndim != 2 or histograms.shape[0] != frames):
        return None
    if (parts is None and expected_parts != 1) or (parts is not None and parts.shape != (frames, expected_parts)):
        return None
    arrays = [histograms, ends] if parts is None else [histograms, ends, parts]
    if any(not np.issubdtype(values.dtype, np.integer) for values in arrays):
        return None

    stride = histograms.shape[1] + expected_parts
    modulus = 1 << 32
    counters = ends[indices].astype(np.int64)
    if histograms.shape[1]:
        starts = histograms[indices, 0].astype(np.int64)
    else:
        starts = counters if parts is None else parts[indices, 0].astype(np.int64)
    if np.any((counters - starts) % modulus + 1 != stride):
        return None
    advance = np.diff(counters) % modulus
    if np.any((advance == 0) | (advance >= modulus // 2) | (advance % stride != 0)):
        return None
    return int(np.sum(advance // stride - 1))


@dataclass(frozen=True)
class TransferSummary:
    mode: str
    data_kind: str
    period_ms: float
    iterations: int | None
    objects: int | None
    frames: int
    requested_frames: int | None
    capture_error: str
    payload_bytes: NDArray[np.float64]
    result_bytes: NDArray[np.float64]
    histogram_bytes: NDArray[np.float64]
    intervals_ms: NDArray[np.float64]
    decode_ms: NDArray[np.float64]
    actual_fps: float
    bytes_per_second: float
    missing_frames: int | None


def summarize_transfer(path: Path) -> TransferSummary:
    """Measure host receive cadence and goodput from saved driver record sizes."""
    with np.load(path, allow_pickle=False) as data:
        if "sensor" not in data or data["sensor"].item() != "TMF8829":
            raise ValueError("Select a TMF8829 capture NPZ.")
        mode = str(data["mode"].item()) if "mode" in data else ""
        counters = data.get("result_frame_number")
        if not mode or counters is None or counters.ndim != 1 or not counters.size:
            raise ValueError("This capture does not contain measurement counters and mode metadata.")
        rows = int(mode.split("x")[1])
        frames = counters.size
        indices = np.arange(frames, dtype=np.int64)
        intervals, decode, fps = capture_cadence(data, frames, indices)
        missing = estimate_missing_measurements(data, frames, rows, indices)
        traffic = []
        for field in ("result_bytes", "histogram_bytes", "reference_bytes"):
            values = data.get(field)
            if values is None or values.shape != (frames,):
                traffic.append(np.full(frames, np.nan))
            else:
                traffic.append(np.where(np.isfinite(values) & (values >= 0), values, np.nan))
        result_bytes, histogram_bytes, reference_bytes = traffic
        payload = result_bytes + histogram_bytes + reference_bytes
        # Frame zero arrived before the measured receive window.
        goodput = float(payload[1:].mean() * fps) if np.isfinite(fps) else np.nan
        return TransferSummary(
            mode=mode,
            data_kind=str(data.get("data_kind", "histogram")),
            period_ms=float(data.get("period_ms", np.nan)),
            iterations=int(data["iterations"]) if "iterations" in data else None,
            objects=int(data["objects"]) if "objects" in data else None,
            frames=frames,
            requested_frames=int(data["requested_frames"]) if "requested_frames" in data else None,
            capture_error=str(data.get("capture_error", "")),
            payload_bytes=payload,
            result_bytes=result_bytes,
            histogram_bytes=histogram_bytes,
            intervals_ms=intervals,
            decode_ms=decode,
            actual_fps=fps,
            bytes_per_second=goodput,
            missing_frames=missing,
        )
