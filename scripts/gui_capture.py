"""View or record TMF8829 histograms while the official desktop GUI controls the Shield."""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import math

import zmq

from src.data_typec_capture import DEFAULT_DRIVER
from src.gui_capture import record, view_live
from scripts.temporal_analysis import print_temporal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver-dir", type=Path, default=DEFAULT_DRIVER, help="Official Python driver repository")
    parser.add_argument("--frames", type=int, help="Number of complete measurements to save (default: 1)")
    parser.add_argument("--live", action="store_true", help="Show the latest histogram in a live window")
    parser.add_argument("--temporal", action="store_true", help="Print temporal analysis after recording")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), help="Zone for live or temporal view")
    parser.add_argument("--timeout", type=float, default=15.0, help="Seconds to wait for each complete measurement")
    parser.add_argument("--output", type=Path, help="NPZ filename in today's output directory")
    parser.add_argument("--bin-width-ps", type=float, help="Known raw histogram bin width in picoseconds")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin in the saved histogram")
    args = parser.parse_args()
    if args.live and (args.frames is not None or args.output is not None or args.temporal):
        parser.error("Use --frames and --output for recording, or --live for viewing")
    if args.zone is not None and (not (args.live or args.temporal) or min(args.zone) < 0):
        parser.error("--zone requires --live or --temporal and nonnegative row and column indices")
    args.zone = args.zone or (3, 3)
    args.frames = 1 if args.frames is None else args.frames
    if args.frames < 1 or not math.isfinite(args.timeout) or not 0 < args.timeout <= 2_147_483:
        parser.error("--frames must be positive and --timeout must be between 0 (exclusive) and 2147483 seconds")
    if args.output and (args.output.parent != Path(".") or args.output.suffix.lower() != ".npz"):
        parser.error("--output must be a .npz filename. The script chooses the dated output folder.")
    if args.bin_width_ps is not None and (not math.isfinite(args.bin_width_ps) or args.bin_width_ps <= 0):
        parser.error("--bin-width-ps must be positive and finite")
    if args.zero_bin is not None and (not math.isfinite(args.zero_bin) or args.bin_width_ps is None):
        parser.error("--zero-bin must be finite and requires --bin-width-ps")
    try:
        if args.live:
            view_live(args)
        else:
            path = record(args)
            print(f"Saved {path}", flush=True)
            if args.temporal:
                print_temporal(path, zone=args.zone)
    except KeyboardInterrupt:
        print("Live view stopped." if args.live else "Recording cancelled before saving.", file=sys.stderr)
        return 130
    except (OSError, ImportError, ValueError, zmq.ZMQError) as error:
        print(f"TMF8829 GUI capture: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
