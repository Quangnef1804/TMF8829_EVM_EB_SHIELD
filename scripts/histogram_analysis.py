"""Inspect a saved TMF8829 histogram or extract feature maps across its full grid."""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.histogram_analysis import build_feature_maps, inspect_npz, plot_feature_maps, resolve_input, write_npz


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Saved TMF8829 NPZ file")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, help="Frame index (viewer: last, playback: first, maps: all by default)")
    parser.add_argument("--raw", action="store_true", help="Use original bins when the file contains a merged histogram")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin in the histogram being displayed")
    parser.add_argument("--no-plot", action="store_true", help="Print a single histogram without opening a window")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--maps", action="store_true", help="Extract feature maps for the entire grid")
    mode.add_argument("--play", action="store_true", help="Play saved histograms for the selected zone")
    parser.add_argument("--fps", type=float, help="Playback frames per second (default: 5)")
    parser.add_argument("--output", type=Path, help="Maps output path (default: <input>_features.npz)")
    parser.add_argument("--plot-maps", action="store_true", help="Show eight maps for the last processed frame")
    parser.add_argument("--max-peaks", type=int, default=4, help="Peak layers saved per histogram (default: 4)")
    parser.add_argument("--min-snr", type=float, default=5.0, help="Minimum histogram SNR estimate (default: 5)")
    parser.add_argument("--min-prominence", type=float, default=3.0, help="Minimum prominence in counts (default: 3)")
    args = parser.parse_args()
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")

    if args.play and args.no_plot:
        parser.error("--play requires a plot window")
    if args.fps is not None and (not args.play or not np.isfinite(args.fps) or args.fps <= 0):
        parser.error("--fps requires --play and a positive finite frame rate")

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
            default_frame = 0 if args.play else -1
            inspect_npz(path, frame=default_frame if args.frame is None else args.frame, zone=args.zone,
                        zero_bin=args.zero_bin, no_plot=args.no_plot, raw=args.raw,
                        play_fps=(args.fps or 5.0) if args.play else None)
    except (OSError, ImportError, ValueError, KeyError) as error:
        print(f"TMF8829 histogram: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
