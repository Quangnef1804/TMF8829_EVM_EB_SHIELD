"""Inspect a saved TMF8829 histogram or extract feature maps across its full grid."""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "outputs"
JST = timezone(timedelta(hours=9), name="JST")


def daily_output_dir():
    return OUTPUT_ROOT / datetime.now(JST).strftime("%Y%m%d")


def resolve_input(path):
    path = path.expanduser()
    if path.is_file() or path.parent != Path("."):
        return path
    return daily_output_dir() / path.name


def write_npz(output_path, fields):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(dir=output_path.parent, prefix=".tmf8829-", suffix=".npz", delete=False)
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            np.savez_compressed(temporary, **fields)
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return output_path


def describe_histogram_bin(bin_index, count, bin_width_mm, zero_bin):
    description = f"Bin {bin_index} | {count:,} counts"
    if np.isfinite(zero_bin):
        distance_mm = (bin_index - zero_bin) * bin_width_mm
        description += f" | {distance_mm:.2f} mm"
    return description


def plot_histogram(histogram, zone, firmware_ranges, bin_width_mm, zero_bin):
    import matplotlib.pyplot as plt

    bins = np.arange(histogram.size)
    _, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    ax.plot(bins, histogram, color="tab:blue", linewidth=1.3)
    ax.set(title=f"TMF8829 histogram - zone [{zone[0]}, {zone[1]}]\n{firmware_ranges}",
           xlabel="Bin index", ylabel="Counts", xlim=(-0.5, histogram.size - 0.5))
    ax.set_ylim(bottom=0)
    ax.minorticks_on()
    ax.set_xticks(bins[::max(1, histogram.size // 16)])
    ax.grid(which="major", color="0.78", linewidth=0.8)
    ax.grid(which="minor", color="0.91", linewidth=0.5)

    if np.isfinite(zero_bin):
        distance_axis = ax.secondary_xaxis("top", functions=(
            lambda index: (index - zero_bin) * bin_width_mm,
            lambda distance: distance / bin_width_mm + zero_bin,
        ))
        distance_axis.set_xlabel("Estimated distance from the supplied zero bin (mm)")

    def format_coord(x, _y):
        index = int(round(x))
        if 0 <= index < histogram.size:
            return describe_histogram_bin(index, histogram[index], bin_width_mm, zero_bin)
        return ""

    ax.format_coord = format_coord
    if np.any(histogram):
        peak_bin = int(np.argmax(histogram))
        count = histogram[peak_bin]
        ax.axvline(peak_bin, color="tab:red", linestyle="--", alpha=0.65)
        ax.scatter(peak_bin, count, color="tab:red", zorder=3)
        label = describe_histogram_bin(peak_bin, count, bin_width_mm, zero_bin).replace(" | ", "\n")
        on_left = peak_bin < histogram.size / 2
        ax.annotate("Peak\n" + label, xy=(peak_bin, count),
                    xytext=(14 if on_left else -14, -12), textcoords="offset points",
                    ha="left" if on_left else "right", va="top",
                    bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="tab:red"))
    else:
        ax.text(0.5, 0.85, "All bins are zero", transform=ax.transAxes, ha="center")
    plt.show()


def select_histograms(data, raw):
    if "sensor" not in data or data["sensor"].item() != "TMF8829":
        raise ValueError("Select a TMF8829 capture NPZ.")

    stored = data["voxel"]
    if raw and "voxel_raw" in data:
        return data["voxel_raw"], "voxel_raw", stored.shape[-1]
    if raw and "bin_merge_factor" in data and int(data["bin_merge_factor"]) > 1:
        raise ValueError("The file uses merged bins and does not contain the original histogram.")
    return stored, "voxel", stored.shape[-1]


def inspect_npz(path, *, frame=-1, zone=(3, 3), zero_bin=None, no_plot=False, raw=False):
    print(f"Reading {path}...", flush=True)
    with np.load(path, allow_pickle=False) as data:
        voxel, histogram_key, stored_bins = select_histograms(data, raw)
        use_raw = histogram_key == "voxel_raw"
        distances = data["distance_mm"]
        row, col = zone
        print(f"  Histogram grid {voxel.shape}, reference {data['calib'].shape}", flush=True)
        if not -len(voxel) <= frame < len(voxel):
            raise ValueError(f"Frame {frame} is out of range for {len(voxel)} saved frames.")
        if not (0 <= row < voxel.shape[1] and 0 <= col < voxel.shape[2]):
            raise ValueError(f"Zone [{row}, {col}] is outside the saved grid.")
        histogram = voxel[frame, row, col]
        bin_width_mm = float(data["bin_width_mm"])
        if use_raw:
            bin_width_mm *= stored_bins / voxel.shape[-1]
        if zero_bin is None:
            zero_bin = np.nan if use_raw else float(data["zero_bin"])
        if np.isfinite(zero_bin) and not (np.isfinite(bin_width_mm) and bin_width_mm > 0):
            raise ValueError("A calibrated bin width is required to show the distance axis.")
        peaks = [f"peak {index + 1} = {distance:.2f} mm"
                 for index, distance in enumerate(distances[frame, row, col]) if np.isfinite(distance)]
        ranges = "Firmware range: " + (", ".join(peaks) if peaks else "no valid return")

    print(f"Histogram for zone [{row}, {col}] ({histogram.size} bins)", flush=True)
    print(histogram.tolist())
    print(ranges)
    if np.any(histogram):
        peak_bin = int(np.argmax(histogram))
        print("Peak: " + describe_histogram_bin(peak_bin, histogram[peak_bin], bin_width_mm, zero_bin))
    if not no_plot:
        plot_histogram(histogram, zone, ranges, bin_width_mm, zero_bin)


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


def extract_histogram_features(voxel, *, max_peaks, min_snr, min_prominence):
    from scipy.signal import find_peaks

    if voxel.ndim != 4 or any(size == 0 for size in voxel.shape) or voxel.shape[-1] < 3:
        raise ValueError("Histograms must have shape (frames, rows, columns, bins), with at least three bins.")
    if not np.issubdtype(voxel.dtype, np.number) or np.iscomplexobj(voxel):
        raise ValueError("Histogram counts must be real numbers.")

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
            peak_count[zone] = peaks.size
            strengths = histogram[peaks] - baseline
            peak_order = np.argsort(-strengths, kind="stable")[:max_peaks]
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
        voxel, histogram_key, _ = select_histograms(data, raw)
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

        print(f"Analyzing {len(frame_indices)} frame(s), {voxel.shape[1]} rows x {voxel.shape[2]} columns, "
              f"{voxel.shape[-1]} bins per zone...", flush=True)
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
        maps.update(
            firmware_distance_map=firmware_distances,
            firmware_confidence_map=confidence,
            sensor="TMF8829",
            mode=f"{cols}x{rows}",
            source_npz=str(path.resolve()),
            source_histogram_key=histogram_key,
            histogram_bins=voxel.shape[-1],
            frame_indices=frame_indices,
            max_peaks=max_peaks,
            min_snr=min_snr,
            min_prominence=min_prominence,
        )
        for key in ("result_frame_number", "result_frame_numbers", "received_unix_ns"):
            if key in data and data[key].shape[:1] == voxel.shape[:1]:
                maps[key] = data[key][frame_indices]
    return maps


def plot_feature_maps(maps):
    import matplotlib.pyplot as plt

    plots = (
        ("peak_position_map", "Peak position", "Bin"),
        ("peak_amplitude_map", "Peak amplitude above background", "Counts"),
        ("snr_map", "Histogram SNR estimate", "Ratio"),
        ("fwhm_map", "Peak width at half maximum", "Bins"),
        ("background_map", "Background", "Counts per bin"),
        ("peak_count_map", "Detected peaks", "Peaks per zone"),
        ("firmware_distance_map", "Firmware distance", "mm"),
        ("firmware_confidence_map", "Firmware confidence", "Decoded SNR"),
    )
    figure, panels = plt.subplots(2, 4, figsize=(16, 7), layout="constrained")
    figure.suptitle(f"TMF8829 {maps['mode']} - frame {maps['frame_indices'][-1]}")
    colors = plt.get_cmap("viridis").with_extremes(bad="#e5e7eb")
    for ax, (key, title, unit) in zip(panels.flat, plots):
        grid = maps[key][-1]
        if grid.ndim == 3:
            grid = grid[..., 0]
            title += " (peak 1)"
        image = ax.imshow(np.ma.masked_invalid(grid), cmap=colors, interpolation="nearest")
        ax.set(title=title, xlabel="Column", ylabel="Row")
        figure.colorbar(image, ax=ax, label=unit, shrink=0.82)
    plt.show()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Saved TMF8829 NPZ file")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, help="Frame index (viewer: last, maps: all by default)")
    parser.add_argument("--raw", action="store_true", help="Use original bins when the file contains a merged histogram")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin in the histogram being displayed")
    parser.add_argument("--no-plot", action="store_true", help="Print a single histogram without opening a window")
    parser.add_argument("--maps", action="store_true", help="Extract feature maps for the entire grid")
    parser.add_argument("--output", type=Path, help="Maps output path (default: <input>_features.npz)")
    parser.add_argument("--plot-maps", action="store_true", help="Show eight maps for the last processed frame")
    parser.add_argument("--max-peaks", type=int, default=4, help="Peak layers saved per histogram (default: 4)")
    parser.add_argument("--min-snr", type=float, default=5.0, help="Minimum histogram SNR estimate (default: 5)")
    parser.add_argument("--min-prominence", type=float, default=3.0, help="Minimum prominence in counts (default: 3)")
    args = parser.parse_args()
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")

    if (args.output or args.plot_maps) and not args.maps:
        parser.error("--output and --plot-maps require --maps")
    if args.maps:
        if args.zero_bin is not None:
            parser.error("--maps uses histogram bins without a distance-axis calibration")
        if args.max_peaks < 1 or not (
            np.isfinite(args.min_snr) and args.min_snr > 0
            and np.isfinite(args.min_prominence) and args.min_prominence > 0
        ):
            parser.error("--max-peaks, --min-snr and --min-prominence must be positive and finite")

    try:
        path = resolve_input(args.input)
        if args.maps:
            output = args.output or path.with_name(f"{path.stem}_features.npz")
            if output.suffix.lower() != ".npz" or output.resolve() == path.resolve():
                raise ValueError("The output must be an NPZ path different from the input.")
            maps = build_feature_maps(
                path, frame=args.frame, raw=args.raw, max_peaks=args.max_peaks,
                min_snr=args.min_snr, min_prominence=args.min_prominence,
            )
            write_npz(output, maps)
            print(f"Saved {output.resolve()}", flush=True)
            if args.plot_maps:
                plot_feature_maps(maps)
        else:
            inspect_npz(path, frame=-1 if args.frame is None else args.frame, zone=args.zone,
                        zero_bin=args.zero_bin, no_plot=args.no_plot, raw=args.raw)
    except (OSError, ImportError, ValueError, KeyError) as error:
        print(f"TMF8829 histogram: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
