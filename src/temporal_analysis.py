"""Time-of-flight calculations for histogram bins and firmware distances."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike, NDArray


from .capture_io import histogram_timing, select_histograms
from .histogram_analysis import DEFAULT_MIN_PROMINENCE, DEFAULT_MIN_SNR, extract_histogram_features
from .transfer_analysis import capture_cadence, estimate_missing_measurements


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
    peak_count: NDArray[np.uint32]
    histogram_key: str
    histogram_bins: int
    serial_number: int | None


def analyze_capture(path: Path, *, zone: tuple[int, int] = (3, 3), frame: int | None = None,
                    raw: bool = False, bin_width_ps: float | None = None, zero_bin: float | None = None,
                    reference_mm: float | None = None,
                    peak_window: tuple[int, int] | None = None) -> CaptureTiming:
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

        width, origin = histogram_timing(data, key, bins, stored_bins)
        if bin_width_ps is not None:
            width = bin_width_ps
        if zero_bin is not None:
            origin = zero_bin
        width = width if np.isfinite(width) and width > 0 else np.nan
        origin = origin if np.isfinite(origin) else np.nan
        intervals, decode, fps = capture_cadence(data, frames, indices)
        missing = estimate_missing_measurements(data, frames, rows, indices)
        serial = data.get("serial_number")
        serial_number = (int(serial) or None) if serial is not None else None

    features = extract_histogram_features(histograms, max_peaks=1, min_snr=DEFAULT_MIN_SNR,
                                          min_prominence=DEFAULT_MIN_PROMINENCE, peak_window=peak_window)
    peak_bins = features["peak_position_map"][:, 0, 0, 0]
    fwhm = features["fwhm_map"][:, 0, 0, 0].astype(np.float64)
    offset_ns = float(bin_time_ns(origin, width))
    reference = np.nan if reference_mm is None else reference_mm
    timing = compare_timing(peak_bins, width, firmware_mm, reference_mm=reference, offset_ns=offset_ns)
    return CaptureTiming(f"{cols}x{rows}", indices, width, origin, fwhm, firmware_mm, timing,
                         intervals, decode, fps, missing, features["peak_count_map"][:, 0, 0],
                         key, bins, serial_number)


@dataclass(frozen=True)
class OffsetComparison:
    reference: float
    offset: float
    fit_count: int
    before: NDArray[np.float64]
    after: NDArray[np.float64]


@dataclass(frozen=True)
class ErrorMetrics:
    count: int
    mean: float
    bias: float
    mae: float
    rmse: float
    sd: float
    p95_absolute_error: float


@dataclass(frozen=True)
class CalibrationEvaluation:
    calibration: CaptureTiming
    validation: CaptureTiming
    firmware: OffsetComparison
    histogram: OffsetComparison
    histogram_issue: str | None


def error_metrics(values: NDArray[np.float64], reference: float) -> ErrorMetrics:
    """Summarize measurements and their signed residuals in the original units."""
    valid = values[np.isfinite(values)]
    if not valid.size:
        return ErrorMetrics(0, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan)
    errors = valid - reference
    absolute = np.abs(errors)
    sd = float(errors.std(ddof=1)) if errors.size > 1 else np.nan
    return ErrorMetrics(int(valid.size), float(valid.mean()), float(errors.mean()), float(absolute.mean()),
                        float(np.sqrt(np.mean(errors ** 2))), sd, float(np.percentile(absolute, 95)))


def _compare_offsets(fit_values, fit_reference, validation_values, reference, *, baseline_offset=0.0):
    residuals = fit_values[np.isfinite(fit_values)] - fit_reference
    offset = float(np.median(residuals)) if residuals.size else np.nan
    return OffsetComparison(reference, offset, int(residuals.size), validation_values - baseline_offset,
                            validation_values - offset)


def _select_firmware_return(capture: CaptureTiming, slot: int | None) -> NDArray[np.float64]:
    distances = capture.firmware_mm
    slots = distances.shape[1]
    if slots == 0:
        return np.full(len(capture.frame_indices), np.nan)
    if slot is not None:
        if not 1 <= slot <= slots:
            raise ValueError(f"Firmware return {slot} is outside the {slots} saved slots.")
        return distances[:, slot - 1]

    valid = np.isfinite(distances)
    return np.where(valid.sum(axis=1) == 1, np.nansum(distances, axis=1), np.nan)


def evaluate_calibration(calibration_path: Path, validation_path: Path, *, calibration_mm: float,
                         reference_mm: float, zone: tuple[int, int] = (3, 3), frame: int | None = None,
                         raw: bool = False, bin_width_ps: float | None = None, zero_bin: float | None = None,
                         firmware_return: int | None = None, calibration_peak_window: tuple[int, int] | None = None,
                         peak_window: tuple[int, int] | None = None) -> CalibrationEvaluation:
    """Fit one offset per signal from a reference capture and score a separate capture."""
    if not all(np.isfinite(value) and value > 0 for value in (calibration_mm, reference_mm)):
        raise ValueError("Calibration and validation reference distances must be positive and finite.")
    if calibration_path.samefile(validation_path):
        raise ValueError("Use separate calibration and validation captures.")
    calibration = analyze_capture(calibration_path, zone=zone, raw=raw, bin_width_ps=bin_width_ps,
                                  peak_window=calibration_peak_window, reference_mm=calibration_mm)
    validation = analyze_capture(validation_path, zone=zone, frame=frame, raw=raw, bin_width_ps=bin_width_ps,
                                 zero_bin=zero_bin, peak_window=peak_window, reference_mm=reference_mm)
    if calibration.mode != validation.mode:
        raise ValueError(f"Calibration and validation require the same mode ({calibration.mode} vs {validation.mode}).")
    if (calibration.serial_number is not None and validation.serial_number is not None
            and calibration.serial_number != validation.serial_number):
        raise ValueError("Calibration and validation require captures from the same sensor.")

    firmware = _compare_offsets(_select_firmware_return(calibration, firmware_return), calibration_mm,
                                _select_firmware_return(validation, firmware_return), reference_mm)
    fit_peaks = np.where(calibration.peak_count == 1, calibration.timing.peak_axis_ns, np.nan)
    validation_peaks = np.where(validation.peak_count == 1, validation.timing.peak_axis_ns, np.nan)
    histogram_issue = None
    if not np.isfinite([calibration.bin_width_ps, validation.bin_width_ps]).all():
        histogram_issue = "Bin width is missing. Supply --bin-width-ps if the width is known for both captures."
    elif ((calibration.histogram_key, calibration.histogram_bins) != (validation.histogram_key, validation.histogram_bins)
          or not np.isclose(calibration.bin_width_ps, validation.bin_width_ps)):
        histogram_issue = "The captures use different histogram axes. Use matching bin layouts and widths."
    if histogram_issue is not None:
        fit_peaks = np.full_like(fit_peaks, np.nan)

    baseline_offset = (float(bin_time_ns(validation.zero_bin, validation.bin_width_ps))
                       if np.isfinite(validation.zero_bin) else 0.0)
    histogram = _compare_offsets(fit_peaks, calibration.timing.theoretical_tof_ns, validation_peaks,
                                 validation.timing.theoretical_tof_ns, baseline_offset=baseline_offset)
    return CalibrationEvaluation(calibration, validation, firmware, histogram, histogram_issue)
