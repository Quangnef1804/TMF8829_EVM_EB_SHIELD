"""Capture TMF8829 EVM Shield histograms through the ams OSRAM USB/SPI driver.

The driver defaults to drivers/tmf8829_driver_python in this project.
Captures go to outputs/YYYYMMDD in Japan Standard Time. Use --input to inspect a
saved NPZ without connecting the board.
"""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.data_typec_capture import DEFAULT_DRIVER, MODES, capture, grid_shape
from src.histogram_analysis import daily_output_dir, inspect_npz, resolve_input
from scripts.temporal_analysis import print_temporal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver-dir", type=Path, default=DEFAULT_DRIVER,
                        help="Override the bundled ams OSRAM Python driver directory")
    parser.add_argument("--mode", choices=MODES, default="8x8", help="Capture mode (default: 8x8 high accuracy)")
    parser.add_argument("--frames", type=int, default=1, help="Number of complete measurements to save")
    parser.add_argument("--period-ms", type=int, help="Measurement period (default: 300 ms, 3000 ms for 32x32 and 48x32)")
    parser.add_argument("--iterations", type=int, default=500, help="Firmware iteration setting in kilopulses")
    parser.add_argument("--timeout", type=float, default=5.0, help="Seconds to wait for a driver frame")
    parser.add_argument("--output", type=Path, help="NPZ filename in today's output folder (default: tmf8829_<mode>.npz)")
    parser.add_argument("--input", type=Path, help="Inspect a previously captured NPZ without hardware")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, help="Frame index (histogram: last, temporal: all by default)")
    parser.add_argument("--temporal", action="store_true", help="Print temporal analysis in the terminal")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin for an estimated distance axis")
    parser.add_argument("--no-plot", action="store_true", help="Print the histogram without opening a window")
    args = parser.parse_args()
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")
    if args.input is None:
        filename = args.output if args.output is not None else Path(f"tmf8829_{args.mode}.npz")
        if filename.parent != Path(".") or filename.suffix.lower() != ".npz":
            parser.error("--output must be a .npz filename. The script chooses the dated output folder.")
        if args.frames < 1 or not 1 <= args.iterations <= 65535:
            parser.error("--frames must be positive and --iterations must be between 1 and 65535")
        if args.period_ms is not None and not 1 <= args.period_ms <= 65535:
            parser.error("--period-ms must be between 1 and 65535")
        if not np.isfinite(args.timeout) or args.timeout <= 0:
            parser.error("--timeout must be positive and finite")
        rows, columns = grid_shape(args.mode)
        row, col = args.zone
        if not (0 <= row < rows and 0 <= col < columns) or (
            args.frame is not None and not -args.frames <= args.frame < args.frames
        ):
            parser.error("--zone or --frame is outside the requested capture")

    try:
        if args.input is not None:
            path = resolve_input(args.input)
        else:
            path = capture(args, daily_output_dir() / filename.name)
        if args.temporal:
            print("[5/5] Analyzing capture timing...", flush=True)
            print_temporal(path, frame=args.frame, zone=args.zone, zero_bin=args.zero_bin)
        else:
            print("[5/5] Inspecting the saved histogram...", flush=True)
            frame = -1 if args.frame is None else args.frame
            inspect_npz(path, frame=frame, zone=args.zone, zero_bin=args.zero_bin, no_plot=args.no_plot)
    except KeyboardInterrupt:
        print("Capture cancelled.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"TMF8829: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
