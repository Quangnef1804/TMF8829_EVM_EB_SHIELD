"""Time-of-flight calculations for histogram bins and firmware distances."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike, NDArray


if __package__:
    from .histogram_analysis import extract_histogram_features, select_histograms
else:
    from histogram_analysis import extract_histogram_features, select_histograms


LIGHT_SPEED_MM_PER_PS = 0.299792458


@dataclass(frozen=True)
class TimingSeries:
    peak_bin: NDArray[np.float64]
    peak_axis_ns: NDArray[np.float64]
    theoretical_tof_ns: float
    histogram_tof_ns: NDArray[np.float64]
    firmware_tof_ns: NDArray[np.float64]
    histogram_error_ns: NDArray[np.float64]
    firmware_error_ns: NDArray[np.float64]


def distance_to_tof_ns(distance_mm: ArrayLike) -> NDArray[np.float64]:
    """Convert a one-way distance in millimeters to round-trip nanoseconds."""
    return np.asarray(distance_mm, dtype=np.float64) * (2 / (1000 * LIGHT_SPEED_MM_PER_PS))


def bin_time_ns(position: ArrayLike, width_ps: float) -> NDArray[np.float64]:
    """Return nanoseconds along the histogram axis, before zero calibration."""
    return np.asarray(position, dtype=np.float64) * (width_ps / 1000)


def compare_timing(peak_bin: ArrayLike, width_ps: float, firmware_mm: ArrayLike, *,
                   reference_mm: float = np.nan, offset_ns: float = np.nan) -> TimingSeries:
    """Evaluate histogram and firmware-equivalent times against a measured reference."""
    peaks = np.asarray(peak_bin, dtype=np.float64)
    peak_axis = bin_time_ns(peaks, width_ps)
    theoretical = float(distance_to_tof_ns(reference_mm))
    histogram = peak_axis - offset_ns
    firmware = np.asarray(firmware_mm, dtype=np.float64)
    firmware = distance_to_tof_ns(np.where(np.isfinite(firmware) & (firmware > 0), firmware, np.nan))
    return TimingSeries(peaks, peak_axis, theoretical, histogram, firmware,
                        histogram - theoretical, firmware - theoretical)


@dataclass(frozen=True)
class CaptureTiming:
    mode: str
    frame_indices: NDArray[np.int64]
    bin_width_ps: float
    zero_bin: float
    fwhm_bins: NDArray[np.float64]
    firmware_mm: NDArray[np.float64]
    timing: TimingSeries
    intervals_ms: NDArray[np.float64]
    decode_ms: NDArray[np.float64]
    actual_fps: float
    missing_frames: int | None


def _capture_cadence(data, frames: int, indices: NDArray[np.int64]):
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


def _missing_measurements(data, frames: int, rows: int, indices: NDArray[np.int64]) -> int | None:
    """Use a complete, consistent group of sensor records as one measurement."""
    if indices.size < 2:
        return None
    histograms = data.get("histogram_frame_numbers")
    ends = data.get("result_frame_number")
    parts = data.get("result_frame_numbers")
    expected_parts = 1 if rows <= 16 else 2
    if (ends is None or ends.shape != (frames,) or histograms is None
            or histograms.ndim != 2 or histograms.shape[0] != frames or not histograms.shape[1]):
        return None
    if (parts is None and expected_parts != 1) or (parts is not None and parts.shape != (frames, expected_parts)):
        return None
    arrays = [histograms, ends] if parts is None else [histograms, ends, parts]
    if any(not np.issubdtype(values.dtype, np.integer) for values in arrays):
        return None

    stride = histograms.shape[1] + expected_parts
    modulus = 1 << 32
    counters = ends[indices].astype(np.int64)
    starts = histograms[indices, 0].astype(np.int64)
    if np.any((counters - starts) % modulus + 1 != stride):
        return None
    advance = np.diff(counters) % modulus
    if np.any((advance == 0) | (advance >= modulus // 2) | (advance % stride != 0)):
        return None
    return int(np.sum(advance // stride - 1))


def analyze_capture(path: Path, *, zone: tuple[int, int] = (3, 3), frame: int | None = None,
                    raw: bool = False, bin_width_ps: float | None = None, zero_bin: float | None = None,
                    reference_mm: float | None = None) -> CaptureTiming:
    """Analyze one zone from an NPZ, using one saved frame or the full sequence."""
    with np.load(path, allow_pickle=False) as data:
        voxel, key, stored_bins = select_histograms(data, raw)
        if voxel.ndim != 4 or any(size == 0 for size in voxel.shape) or voxel.shape[-1] < 3:
            raise ValueError("Expected a nonempty histogram grid (frames, rows, columns, bins).")
        frames, rows, cols, bins = voxel.shape
        row, col = zone
        if not (0 <= row < rows and 0 <= col < cols):
            raise ValueError(f"Zone [{row}, {col}] is outside the {cols}x{rows} grid.")
        if frame is not None and not -frames <= frame < frames:
            raise ValueError(f"Frame {frame} is out of range for the {frames} saved frames.")
        indices = np.arange(frames, dtype=np.int64) if frame is None else np.array([frame % frames], dtype=np.int64)
        histograms = voxel[indices, row:row + 1, col:col + 1]
        distances = data.get("distance_mm")
        if distances is not None and (distances.ndim != 4 or distances.shape[:3] != voxel.shape[:3]):
            raise ValueError("Firmware distances must match the histogram grid.")
        firmware_mm = (np.empty((len(indices), 0)) if distances is None
                       else distances[indices, row, col].astype(np.float64, copy=True))
        firmware_mm[~np.isfinite(firmware_mm) | (firmware_mm <= 0)] = np.nan

        width = float(data.get("bin_width_ps", np.nan))
        origin = float(data.get("zero_bin", np.nan))
        if key == "voxel_raw":
            factor = bins / stored_bins
            native_width = float(data.get("raw_bin_width_ps", np.nan))
            width = native_width if np.isfinite(native_width) and native_width > 0 else width / factor
            # The stored zero is expressed in the exported bins. Native bins require their own calibration.
            origin = np.nan
        if bin_width_ps is not None:
            width = bin_width_ps
        if zero_bin is not None:
            origin = zero_bin
        width = width if np.isfinite(width) and width > 0 else np.nan
        origin = origin if np.isfinite(origin) else np.nan
        intervals, decode, fps = _capture_cadence(data, frames, indices)
        missing = _missing_measurements(data, frames, rows, indices)

    features = extract_histogram_features(histograms, max_peaks=1, min_snr=5, min_prominence=3)
    peak_bins = features["peak_position_map"][:, 0, 0, 0]
    fwhm = features["fwhm_map"][:, 0, 0, 0].astype(np.float64)
    offset_ns = float(bin_time_ns(origin, width))
    reference = np.nan if reference_mm is None else reference_mm
    timing = compare_timing(peak_bins, width, firmware_mm, reference_mm=reference, offset_ns=offset_ns)
    return CaptureTiming(f"{cols}x{rows}", indices, width, origin, fwhm, firmware_mm, timing,
                         intervals, decode, fps, missing)
