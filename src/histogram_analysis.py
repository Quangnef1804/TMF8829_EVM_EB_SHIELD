"""Inspect a TMF8829 histogram from a saved NPZ file."""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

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


def inspect_npz(path, *, frame=-1, zone=(3, 3), zero_bin=None, no_plot=False, raw=False):
    print(f"Reading {path}...", flush=True)
    with np.load(path, allow_pickle=False) as data:
        if "sensor" not in data or data["sensor"].item() != "TMF8829":
            raise ValueError("Select an NPZ captured by this TMF8829 script.")
        stored_voxel = data["voxel"]
        use_raw = raw and "voxel_raw" in data
        voxel = data["voxel_raw"] if use_raw else stored_voxel
        merge_factor = int(data["bin_merge_factor"]) if "bin_merge_factor" in data else 1
        if raw and not use_raw and merge_factor > 1:
            raise ValueError("The file uses merged bins and does not contain the original histogram.")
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
            bin_width_mm *= stored_voxel.shape[-1] / voxel.shape[-1]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Saved TMF8829 NPZ file")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, default=-1, help="Frame index to show (default: last)")
    parser.add_argument("--raw", action="store_true", help="Use original bins when the file contains a merged histogram")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin in the histogram being displayed")
    parser.add_argument("--no-plot", action="store_true", help="Print the histogram without opening a window")
    args = parser.parse_args()
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")

    try:
        inspect_npz(resolve_input(args.input), frame=args.frame, zone=args.zone, zero_bin=args.zero_bin,
                    no_plot=args.no_plot, raw=args.raw)
    except (OSError, ValueError, KeyError) as error:
        print(f"TMF8829 histogram: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
