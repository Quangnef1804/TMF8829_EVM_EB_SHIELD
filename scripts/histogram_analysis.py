"""Inspect a saved TMF8829 histogram or extract feature maps across its full grid."""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.capture_io import resolve_input, write_npz
from src.histogram_analysis import (
    DEFAULT_MAX_PEAKS,
    DEFAULT_MIN_PROMINENCE,
    DEFAULT_MIN_SNR,
    build_feature_maps,
    build_histogram_trace,
    histogram_comparison_axis,
    summarize_series,
)
from src.histogram_view import inspect_npz, plot_feature_maps, plot_histogram_comparison, plot_series_maps


def print_series(maps, summary, zone, zero_bin, match_bins):
    row, col = zone
    frames = len(maps["frame_indices"])
    width_ps = maps["bin_width_ps"]
    origin = maps["zero_bin"] if zero_bin is None else zero_bin
    has_time = np.isfinite(width_ps) and width_ps > 0
    if zero_bin is not None and not has_time:
        raise ValueError("A known bin width is required to use the supplied zero bin.")
    calibrated = np.isfinite(origin)
    print(f"TMF8829 histogram sequence | {maps['mode']} | {frames} frames")
    print(f"Capture: {maps['source_npz']}")
    width_label = f"{width_ps:g} ps/bin" if has_time else "n/a"
    print(f"Bins per zone: {maps['histogram_bins']} | bin width: {width_label}"
          f" | peak matching tolerance (bins): {match_bins:g}")
    multi_rate = summary["multi_peak_rate"]
    print(f"Zones with multiple peaks in at least one frame: {np.count_nonzero(multi_rate)}/{multi_rate.size}")
    print(f"\nZone [{row}, {col}]")
    print(f"Frames with multiple peaks: {multi_rate[row, col]:.1%}")
    gap_bins = summary["median_gap_bins"][row, col]
    gap_ps = summary["median_gap_ps"][row, col]
    if np.isfinite(gap_bins):
        gap = f"{gap_bins:g} bins"
        if has_time:
            gap += f" / {gap_ps:.3f} ps"
        print(f"Median closest peak gap: {gap} | frames with a retained pair: {summary['gap_rate'][row, col]:.1%}")
    else:
        print("Median closest peak gap: n/a")

    print("\nPeak tracks (ordered by detection rate)")
    if has_time:
        print("Track times use " + ("the calibrated zero." if calibrated else "the uncalibrated bin axis."))
    else:
        print("Bin width unavailable. Peak positions and gaps are reported in bins.")
    bins = summary["track_median_bins"][row, col]
    rates = summary["track_detection_rate"][row, col]
    for index, (position, rate) in enumerate(zip(bins, rates), start=1):
        if np.isfinite(position):
            timing = f" | {(position - (origin if calibrated else 0)) * width_ps:.3f} ps" if has_time else ""
            print(f"  Track {index}: median bin {position:g}{timing} | detected in {rate:.1%} of frames")
    if not np.isfinite(bins).any():
        print("  No detected tracks.")

    print("\nFirmware distances by reported return slot")
    for index, (distance, sd, rate) in enumerate(zip(summary["distance_median_mm"][row, col],
                                                      summary["distance_sd_mm"][row, col],
                                                      summary["distance_valid_rate"][row, col]), start=1):
        median = f"{distance:.2f} mm" if np.isfinite(distance) else "n/a"
        spread = f"{sd:.2f} mm" if np.isfinite(sd) else "n/a"
        print(f"  Slot {index}: median {median} | SD {spread} | valid in {rate:.1%} of frames")


def compare_histograms(entries, *, frame, raw, zero_bin, max_peaks, min_snr, min_prominence,
                       axis_kind, normalize, no_plot):
    traces = []
    for label, path, zone in entries:
        trace = build_histogram_trace(resolve_input(path), label, zone, frame=frame, raw=raw, zero_bin=zero_bin,
                                      max_peaks=max_peaks, min_snr=min_snr, min_prominence=min_prominence)
        traces.append(trace)
    axis = histogram_comparison_axis(traces, axis_kind)
    print(f"TMF8829 histogram comparison | {axis.label}")
    print("Display: " + ("normalized by each trace maximum" if normalize else "counts per bin"))
    for note in axis.notes:
        print(note)
    print("Peak metrics are calculated from the unnormalized displayed trace.")
    for trace, x in zip(traces, axis.coordinates):
        print(f"\n{trace.label} | {trace.mode} | zone [{trace.zone[0]}, {trace.zone[1]}] | {trace.frame_label}")
        print(f"  Capture: {trace.path.resolve()}")
        if not trace.peak_bins.size:
            print("  No peak passed the selection.")
        for index, peak in enumerate(trace.peak_bins):
            position = f"bin {peak}"
            if axis.unit != "bin":
                position += f" ({x[peak]:.3f} {axis.unit})"
            fwhm = trace.peak_fwhm[index]
            width = f"{fwhm:.2f} bins" if np.isfinite(fwhm) else "n/a"
            if axis.unit != "bin" and np.isfinite(fwhm):
                width += f" ({fwhm * axis.bin_width(trace):.3f} {axis.unit})"
            print(f"  Peak {index + 1}: {position} | amplitude {trace.peak_amplitude[index]:.2f} counts above background"
                  f" | SNR {trace.peak_snr[index]:.2f} | FWHM {width}")
    if not no_plot:
        plot_histogram_comparison(traces, axis, normalize=normalize)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="Saved TMF8829 NPZ file")
    source.add_argument("--compare", action="append", nargs="+", metavar="VALUE",
                        help="Compare LABEL NPZ [ROW COL]. Repeat once per capture.")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, help="Saved frame index (viewer: last, playback: first, maps/compare: all by default)")
    parser.add_argument("--raw", action="store_true", help="Use original bins when the file contains a merged histogram")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin in the histogram being displayed")
    parser.add_argument("--no-plot", action="store_true", help="Print a histogram or comparison without opening a window")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--maps", action="store_true", help="Extract feature maps for the entire grid")
    mode.add_argument("--play", action="store_true", help="Play saved histograms for the selected zone")
    mode.add_argument("--series", action="store_true", help="Summarize peak repeatability and distance stability")
    parser.add_argument("--axis", choices=("auto", "bin", "ps", "ns"),
                        help="Comparison axis (default: auto, using ps for time)")
    parser.add_argument("--normalize", action="store_true",
                        help="Scale each comparison curve by its own maximum for display")
    parser.add_argument("--fps", type=float, help="Playback frames per second (default: 5)")
    parser.add_argument("--output", type=Path, help="Maps output path (default: <input>_features.npz)")
    parser.add_argument("--plot-maps", action="store_true", help="Show single-frame or sequence maps")
    parser.add_argument("--match-bins", type=float, help="Peak tracking tolerance in selected bins (default: 1)")
    parser.add_argument("--max-peaks", type=int, default=DEFAULT_MAX_PEAKS, help="Peak layers saved per histogram (default: %(default)s)")
    parser.add_argument("--min-snr", type=float, default=DEFAULT_MIN_SNR, help="Minimum histogram SNR estimate (default: %(default)s)")
    parser.add_argument("--min-prominence", type=float, default=DEFAULT_MIN_PROMINENCE, help="Minimum prominence in counts (default: %(default)s)")
    args = parser.parse_args()
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")

    comparisons = []
    if args.compare:
        if len(args.compare) < 2 or args.maps or args.series or args.play:
            parser.error("--compare requires at least two captures and runs as its own mode")
        for entry in args.compare:
            if len(entry) not in (2, 4):
                parser.error("each --compare requires LABEL NPZ [ROW COL]")
            label, path, *coordinates = entry
            try:
                zone = tuple(map(int, coordinates)) if coordinates else tuple(args.zone)
            except ValueError:
                parser.error("comparison zone row and column must be integers")
            comparisons.append((label, Path(path), zone))
        if len({label for label, _, _ in comparisons}) != len(comparisons):
            parser.error("comparison labels must be unique")
    elif args.axis is not None or args.normalize:
        parser.error("--axis and --normalize require --compare")

    if args.play and args.no_plot:
        parser.error("--play requires a plot window")
    if args.fps is not None and (not args.play or not np.isfinite(args.fps) or args.fps <= 0):
        parser.error("--fps requires --play and a positive finite frame rate")

    if args.output and not args.maps:
        parser.error("--output requires --maps")
    if args.plot_maps and not (args.maps or args.series):
        parser.error("--plot-maps requires --maps or --series")
    if args.match_bins is not None and (
        not args.series or not np.isfinite(args.match_bins) or args.match_bins < 0
    ):
        parser.error("--match-bins requires --series and a finite nonnegative tolerance")
    if args.series and args.frame is not None:
        parser.error("--series uses all saved frames")
    if args.maps and args.zero_bin is not None:
        parser.error("--maps uses histogram bins without a distance-axis calibration")
    if args.maps or args.play or args.series or args.compare:
        if args.max_peaks < 1 or not (
            np.isfinite(args.min_snr) and args.min_snr > 0
            and np.isfinite(args.min_prominence) and args.min_prominence > 0
        ):
            parser.error("--max-peaks, --min-snr and --min-prominence must be positive and finite")

    try:
        if comparisons:
            compare_histograms(comparisons, frame=args.frame, raw=args.raw, zero_bin=args.zero_bin,
                               max_peaks=args.max_peaks, min_snr=args.min_snr, min_prominence=args.min_prominence,
                               axis_kind=args.axis or "auto", normalize=args.normalize, no_plot=args.no_plot)
            return 0

        path = resolve_input(args.input)
        if args.maps or args.series:
            output = args.output or path.with_name(f"{path.stem}_features.npz")
            if args.maps and (output.suffix.lower() != ".npz" or output.resolve() == path.resolve()):
                raise ValueError("The output must be an NPZ path different from the input.")
            print(f"Analyzing histograms in {path}...", flush=True)
            maps = build_feature_maps(path, frame=args.frame, raw=args.raw, max_peaks=args.max_peaks,
                                      min_snr=args.min_snr, min_prominence=args.min_prominence)
            if args.series:
                row, col = args.zone
                rows, cols = maps["peak_count_map"].shape[1:]
                if not (0 <= row < rows and 0 <= col < cols):
                    raise ValueError(f"Zone [{row}, {col}] is outside the {cols}x{rows} grid.")
                tolerance = 1.0 if args.match_bins is None else args.match_bins
                summary = summarize_series(maps, match_bins=tolerance)
                print_series(maps, summary, args.zone, args.zero_bin, tolerance)
                if args.plot_maps:
                    plot_series_maps(maps, summary)
            else:
                write_npz(output, maps)
                print(f"Saved {output.resolve()}", flush=True)
                if args.plot_maps:
                    plot_feature_maps(maps)
        else:
            default_frame = 0 if args.play else -1
            inspect_npz(path, frame=default_frame if args.frame is None else args.frame, zone=args.zone,
                        zero_bin=args.zero_bin, no_plot=args.no_plot, raw=args.raw,
                        play_fps=(args.fps or 5.0) if args.play else None, max_peaks=args.max_peaks,
                        min_snr=args.min_snr, min_prominence=args.min_prominence)
    except (OSError, ImportError, ValueError, KeyError) as error:
        print(f"TMF8829 histogram: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
