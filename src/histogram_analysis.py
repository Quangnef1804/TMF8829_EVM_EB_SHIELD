"""Extract histogram features and summarize their repeatability over a capture."""

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.capture_io import histogram_timing, load_zone_histogram, select_histograms


DEFAULT_MAX_PEAKS = 4
DEFAULT_MIN_SNR = 5.0
DEFAULT_MIN_PROMINENCE = 3.0


def measure_fwhm(histogram, position, height, left_bound, right_bound):
    left = np.flatnonzero(histogram[left_bound:position] <= height)
    right = np.flatnonzero(histogram[position + 1:right_bound + 1] <= height)
    if left.size == 0 or right.size == 0:
        return np.nan

    left_bin = left_bound + left[-1]
    right_bin = position + 1 + right[0]
    left_crossing = left_bin + (height - histogram[left_bin]) / (histogram[left_bin + 1] - histogram[left_bin])
    right_crossing = right_bin - (height - histogram[right_bin]) / (histogram[right_bin - 1] - histogram[right_bin])
    return right_crossing - left_crossing


def extract_histogram_features(voxel, *, max_peaks, min_snr, min_prominence, peak_window=None):
    from scipy.signal import find_peaks

    if voxel.ndim != 4 or any(size == 0 for size in voxel.shape) or voxel.shape[-1] < 3:
        raise ValueError("Histograms must have shape (frames, rows, columns, bins), with at least three bins.")
    if not np.issubdtype(voxel.dtype, np.number) or np.iscomplexobj(voxel):
        raise ValueError("Histogram counts must be real numbers.")

    if peak_window is not None and not 0 <= peak_window[0] < peak_window[1] <= voxel.shape[-1]:
        raise ValueError("peak_window must be [start, stop) within the histogram bins.")

    grid_shape = voxel.shape[:-1]
    peak_shape = (*grid_shape, max_peaks)
    positions = np.full(peak_shape, np.nan, dtype=np.float32)
    amplitudes = np.full_like(positions, np.nan)
    snr = np.full_like(positions, np.nan)
    fwhm = np.full_like(positions, np.nan)
    background = np.empty(grid_shape, dtype=np.float32)
    peak_count = np.zeros(grid_shape, dtype=np.uint32)

    for frame_index, frame in enumerate(voxel):
        if not np.isfinite(frame).all() or np.any(frame < 0):
            raise ValueError("Histogram counts must be finite and nonnegative.")
        baselines = np.median(frame, axis=-1)
        background[frame_index] = baselines
        for row, col in np.ndindex(baselines.shape):
            histogram = frame[row, col]
            baseline = baselines[row, col]
            noise = np.sqrt(max(baseline, 1.0))
            peaks, _ = find_peaks(histogram, height=baseline + min_snr * noise, prominence=min_prominence)
            zone = (frame_index, row, col)
            strengths = histogram[peaks] - baseline
            candidates = np.arange(peaks.size)
            if peak_window is not None:
                candidates = candidates[(peaks >= peak_window[0]) & (peaks < peak_window[1])]
            peak_count[zone] = candidates.size
            peak_order = candidates[np.argsort(-strengths[candidates], kind="stable")[:max_peaks]]
            for layer, peak_index in enumerate(peak_order):
                position = peaks[peak_index]
                amplitude = strengths[peak_index]
                left_bound = peaks[peak_index - 1] if peak_index > 0 else 0
                right_bound = peaks[peak_index + 1] if peak_index + 1 < peaks.size else histogram.size - 1
                target = (*zone, layer)
                positions[target] = position
                amplitudes[target] = amplitude
                snr[target] = amplitude / noise
                fwhm[target] = measure_fwhm(histogram, position, baseline + amplitude / 2, left_bound, right_bound)

    return {
        "peak_position_map": positions,
        "peak_amplitude_map": amplitudes,
        "snr_map": snr,
        "fwhm_map": fwhm,
        "background_map": background,
        "peak_count_map": peak_count,
    }


def build_feature_maps(path, *, frame, raw, max_peaks, min_snr, min_prominence):
    with np.load(path, allow_pickle=False) as data:
        voxel, histogram_key, stored_bins = select_histograms(data, raw)
        if voxel.ndim != 4 or len(voxel) == 0:
            raise ValueError("The capture must have a nonempty (frames, rows, columns, bins) histogram array.")
        frame_indices = np.arange(len(voxel))
        if frame is not None:
            if not -len(voxel) <= frame < len(voxel):
                raise ValueError(f"Frame {frame} is out of range for {len(voxel)} saved frames.")
            frame_indices = frame_indices[[frame]]

        distances = data["distance_mm"]
        confidence_codes = data["snr_raw"]
        if (distances.ndim != 4 or distances.shape[:-1] != voxel.shape[:-1] or distances.shape[-1] == 0
                or confidence_codes.shape != distances.shape):
            raise ValueError("Firmware arrays must match the histogram grid and contain a peak axis.")

        maps = extract_histogram_features(
            voxel if frame is None else voxel[frame_indices],
            max_peaks=max_peaks, min_snr=min_snr, min_prominence=min_prominence,
        )
        firmware_distances = distances[frame_indices].astype(np.float32, copy=False)
        codes = confidence_codes[frame_indices]
        confidence = np.full(codes.shape, np.nan, dtype=np.float32)
        valid_distances = np.isfinite(firmware_distances) & (firmware_distances > 0)
        valid_codes = valid_distances & np.isfinite(codes)
        reported_codes = codes[valid_codes]
        if np.any((reported_codes < 0) | (reported_codes > 255) | (reported_codes != np.floor(reported_codes))):
            raise ValueError("Firmware SNR codes must be unsigned 8-bit values or missing.")
        confidence[valid_codes] = reported_codes
        # ams OSRAM AN001096, section 4.6.4.2: logarithmic confidence decoding.
        nonlinear = valid_codes & (codes > 40)
        growth_rate = float(np.float32(1.053676))  # The reference decoder uses a float constant.
        confidence[nonlinear] = np.floor(40 * np.power(growth_rate, codes[nonlinear].astype(np.float64) - 40))
        firmware_distances[~valid_distances] = np.nan

        rows, cols = voxel.shape[1:3]
        width_ps, zero_bin = histogram_timing(data, histogram_key, voxel.shape[-1], stored_bins)
        maps.update(
            firmware_distance_map=firmware_distances,
            firmware_confidence_map=confidence,
            sensor="TMF8829",
            mode=f"{cols}x{rows}",
            source_npz=str(path.resolve()),
            source_histogram_key=histogram_key,
            histogram_bins=voxel.shape[-1],
            bin_width_ps=width_ps,
            zero_bin=zero_bin,
            frame_indices=frame_indices,
            max_peaks=max_peaks,
            min_snr=min_snr,
            min_prominence=min_prominence,
        )
        for key in ("result_frame_number", "result_frame_numbers", "histogram_frame_numbers",
                    "received_unix_ns", "received_monotonic_ns", "decode_duration_ns"):
            if key in data and data[key].shape[:1] == voxel.shape[:1]:
                maps[key] = data[key][frame_indices]
        for key in ("period_ms", "iterations", "serial_number"):
            if key in data:
                maps[key] = data[key]
    return maps


def closest_peak_gap(positions: np.ndarray) -> np.ndarray:
    """Return the closest pair separation per frame, with missing pairs as NaN."""
    if positions.shape[-1] < 2:
        return np.full(positions.shape[:-1], np.nan)
    diffs = np.diff(np.sort(positions, axis=-1), axis=-1)
    nearest = np.min(np.where(np.isfinite(diffs), diffs, np.inf), axis=-1)
    return np.where(np.isfinite(nearest), nearest, np.nan)


def track_peaks(positions: np.ndarray, match_bins: float) -> np.ndarray:
    """Associate peaks in one static zone by bin proximity and return frame-aligned tracks."""
    from scipy.optimize import linear_sum_assignment

    if not np.isfinite(match_bins) or match_bins < 0:
        raise ValueError("Peak matching tolerance must be finite and nonnegative.")
    tracks = []
    counts = []
    centers = []
    for index, frame in enumerate(positions):
        detections = np.sort(frame[np.isfinite(frame)])
        if not detections.size:
            continue
        matched = np.full(detections.size, -1, dtype=int)
        if centers:
            differences = np.abs(detections[:, None] - np.asarray(centers))
            cost = np.where(differences <= match_bins, differences / max(1, match_bins), np.inf)
            # Dummy assignments permit unmatched detections while favoring more valid matches.
            unmatched = np.full((detections.size, detections.size), detections.size + 1.0)
            detection_ids, track_ids = linear_sum_assignment(np.concatenate((cost, unmatched), axis=1))
            accepted = track_ids < len(tracks)
            matched[detection_ids[accepted]] = track_ids[accepted]
        for peak, track in zip(detections, matched):
            if track < 0:
                track = len(tracks)
                tracks.append(np.full(len(positions), np.nan, dtype=np.float32))
                counts.append(0)
                centers.append(float(peak))
            tracks[track][index] = peak
            counts[track] += 1
            centers[track] += (float(peak) - centers[track]) / counts[track]
    if not tracks:
        return np.empty((len(positions), 0), dtype=np.float32)
    order = sorted(range(len(tracks)), key=lambda track: (-counts[track], centers[track]))
    return np.column_stack([tracks[track] for track in order])


def summarize_series(maps: dict, *, match_bins: float) -> dict:
    """Summarize a static sequence using all saved frames and independent firmware slots."""
    positions = maps["peak_position_map"]
    _, rows, columns, slots = positions.shape
    track_bins = np.full((rows, columns, slots), np.nan, dtype=np.float32)
    track_rates = np.zeros_like(track_bins)
    for row, col in np.ndindex(rows, columns):
        tracks = track_peaks(positions[:, row, col], match_bins)[:, :slots]
        retained = tracks.shape[1]
        if retained:
            track_bins[row, col, :retained] = np.nanmedian(tracks, axis=0)
            track_rates[row, col, :retained] = np.isfinite(tracks).mean(axis=0)

    distances = maps["firmware_distance_map"]
    valid = np.isfinite(distances)
    sample_count = valid.sum(axis=0)
    totals = np.nansum(distances, axis=0, dtype=np.float64)
    mean = np.divide(totals, sample_count, out=np.full(totals.shape, np.nan), where=sample_count > 0)
    squared = np.nansum((distances - mean) ** 2, axis=0)
    variance = np.divide(squared, sample_count - 1, out=np.full(totals.shape, np.nan), where=sample_count > 1)
    gaps = closest_peak_gap(positions)
    median_gap = np.ma.median(np.ma.masked_invalid(gaps), axis=0).filled(np.nan)
    width_ps = maps["bin_width_ps"]
    width_ps = width_ps if np.isfinite(width_ps) and width_ps > 0 else np.nan
    gaps_ps = median_gap * width_ps
    return {
        "track_median_bins": track_bins,
        "track_detection_rate": track_rates,
        "multi_peak_rate": (maps["peak_count_map"] >= 2).mean(axis=0),
        "gap_rate": np.isfinite(gaps).mean(axis=0),
        "median_gap_bins": median_gap,
        "median_gap_ps": gaps_ps,
        "median_gap_ns": gaps_ps / 1000,  # Retain the nanosecond field for existing callers.
        "distance_median_mm": np.ma.median(np.ma.masked_invalid(distances), axis=0).filled(np.nan),
        "distance_sd_mm": np.sqrt(variance),
        "distance_valid_rate": valid.mean(axis=0),
    }


@dataclass(frozen=True)
class HistogramTrace:
    """One capture and zone reduced to a single curve with peak features."""

    label: str
    path: Path
    zone: tuple[int, int]
    mode: str
    frame_count: int
    frame_index: int | None
    histogram_key: str
    bin_width_ps: float
    zero_bin: float
    counts: NDArray[np.float64]
    peak_bins: NDArray[np.int64]
    peak_amplitude: NDArray[np.float32]
    peak_snr: NDArray[np.float32]
    peak_fwhm: NDArray[np.float32]

    @property
    def frame_label(self) -> str:
        return f"frame {self.frame_index}" if self.frame_index is not None else f"median of {self.frame_count} frames"


@dataclass(frozen=True)
class ComparisonAxis:
    coordinates: tuple[NDArray[np.float64], ...]
    label: str
    unit: str
    notes: tuple[str, ...] = ()

    def bin_width(self, trace: HistogramTrace) -> float:
        """Return one bin in the units of this axis."""
        if self.unit == "bin":
            return 1.0
        return trace.bin_width_ps / 1000 if self.unit == "ns" else trace.bin_width_ps


def build_histogram_trace(path: Path, label: str, zone: tuple[int, int], *, frame: int | None = None,
                          raw: bool = False, zero_bin: float | None = None,
                          max_peaks: int = DEFAULT_MAX_PEAKS, min_snr: float = DEFAULT_MIN_SNR,
                          min_prominence: float = DEFAULT_MIN_PROMINENCE) -> HistogramTrace:
    """Analyze one saved frame or the per-bin median of the full capture."""
    data = load_zone_histogram(path, zone, raw=raw)
    frames = len(data.counts)
    if frame is None:
        selected = data.counts
    else:
        if not -frames <= frame < frames:
            raise ValueError(f"Frame {frame} is out of range for the {frames} saved frames in {path.name}.")
        frame %= frames
        selected = data.counts[frame:frame + 1]

    if (not np.issubdtype(selected.dtype, np.number) or np.iscomplexobj(selected)
            or not np.isfinite(selected).all() or np.any(selected < 0)):
        raise ValueError(f"Expected finite nonnegative histogram counts in {path.name}.")
    counts = np.median(selected, axis=0).astype(np.float64, copy=False)
    features = extract_histogram_features(counts[None, None, None, :], max_peaks=max_peaks,
                                          min_snr=min_snr, min_prominence=min_prominence)
    positions = features["peak_position_map"][0, 0, 0]
    valid = np.isfinite(positions)
    return HistogramTrace(
        label=label, path=path, zone=zone, mode=data.mode, frame_count=len(selected), frame_index=frame,
        histogram_key=data.histogram_key, bin_width_ps=data.bin_width_ps,
        zero_bin=data.zero_bin if zero_bin is None else zero_bin, counts=counts,
        peak_bins=positions[valid].astype(np.int64),
        peak_amplitude=features["peak_amplitude_map"][0, 0, 0][valid],
        peak_snr=features["snr_map"][0, 0, 0][valid],
        peak_fwhm=features["fwhm_map"][0, 0, 0][valid],
    )


def histogram_comparison_axis(traces: list[HistogramTrace], axis: str = "auto") -> ComparisonAxis:
    """Use bin coordinates for matching grids and per-trace time otherwise."""
    if len(traces) < 2:
        raise ValueError("Select at least two captures to compare.")
    if axis not in ("auto", "bin", "ps", "ns"):
        raise ValueError("The comparison axis must be auto, bin, ps, or ns.")
    widths = np.array([trace.bin_width_ps for trace in traces], dtype=np.float64)
    known_widths = np.isfinite(widths) & (widths > 0)
    equal_widths = known_widths.all() and np.allclose(widths, widths[0])
    equal_shapes = len({trace.counts.size for trace in traces}) == 1
    same_representation = len({(trace.mode, trace.histogram_key) for trace in traces}) == 1
    equal_grid = equal_shapes and (equal_widths or (not known_widths.any() and same_representation))
    zeros = np.array([trace.zero_bin for trace in traces], dtype=np.float64)
    calibrated = bool(np.isfinite(zeros).all())
    different_zeros = calibrated and not np.allclose(zeros, zeros[0])
    indices = tuple(np.arange(trace.counts.size, dtype=np.float64) for trace in traces)
    if axis == "bin" or (axis == "auto" and equal_grid and not (different_zeros and known_widths.all())):
        if not equal_grid:
            raise ValueError("The captures have different or unverified bin grids. Use ps with known bin widths.")
        notes = []
        if not equal_widths:
            notes.append("Bin widths unavailable. Only the bin indices can be compared.")
        if different_zeros:
            notes.append("Calibrated zeros differ. Bin indices are shown without aligning the zeros.")
        return ComparisonAxis(indices, "Bin index", "bin", tuple(notes))

    if not known_widths.all():
        missing = ", ".join(trace.label for trace, valid in zip(traces, known_widths) if not valid)
        raise ValueError(f"Time-axis comparison requires a known bin width for each capture. Missing for {missing}.")
    origins = zeros if calibrated else np.zeros(len(traces))
    unit = "ns" if axis == "ns" else "ps"
    if unit == "ns":
        widths = widths / 1000
    coordinates = tuple((bins - zero) * width for bins, zero, width in zip(indices, origins, widths))
    label = "Calibrated time of flight" if calibrated else "Time on histogram axis"
    notes = []
    if not calibrated:
        notes.append("Time is measured from bin 0 in every capture because at least one zero is unavailable.")
    if not equal_widths:
        notes.append("Bin widths differ. Raw counts are the counts per original bin.")
    return ComparisonAxis(coordinates, f"{label} ({unit})", unit, tuple(notes))


if __name__ == "__main__":
    from scripts.histogram_analysis import main

    raise SystemExit(main())
