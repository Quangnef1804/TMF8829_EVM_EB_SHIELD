"""Capture TMF8829 EVM Shield measurements through the ams OSRAM USB/SPI driver.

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

from src.capture_io import daily_output_dir, resolve_input
from src.data_typec_capture import DEFAULT_DRIVER, MODES, capture, grid_shape
from src.histogram_view import inspect_npz
from src.transfer_analysis import summarize_transfer
from scripts.temporal_analysis import average, measurement, print_temporal


def print_transfer(path: Path) -> bool:
    report = summarize_transfer(path)
    requested = report.requested_frames
    print(f"[5/5] Transfer report | {report.mode} | {report.data_kind}")
    print(f"Capture: {path.resolve()}")
    print(f"Complete measurements: {report.frames}" + (f"/{requested}" if requested is not None else ""))
    if np.isfinite(report.period_ms) and report.period_ms > 0:
        print(f"Requested period: {report.period_ms:g} ms ({1000 / report.period_ms:.2f} FPS)")
    if report.iterations is not None and report.objects is not None:
        print(f"Iterations: {report.iterations}k | reported target slots: {report.objects}")
    print(f"Driver record bytes per measurement: {average(report.payload_bytes, ' B')}")
    print(f"  Results: {average(report.result_bytes, ' B')} | histograms: {average(report.histogram_bytes, ' B')}")
    print(f"Received data rate: {measurement(report.bytes_per_second, ' B/s', 1)}")
    print(f"Actual host FPS: {measurement(report.actual_fps, digits=2)}")
    print(f"Host frame interval: {average(report.intervals_ms, ' ms')}")
    intervals = report.intervals_ms[np.isfinite(report.intervals_ms)]
    interval_p95 = np.percentile(intervals, 95) if intervals.size else np.nan
    print(f"Host frame interval (95th percentile): {measurement(interval_p95, ' ms')}")
    print(f"Python decode time: {average(report.decode_ms, ' ms')}")
    missing = "n/a" if report.missing_frames is None else report.missing_frames
    print(f"Estimated missing measurements between received frames: {missing}")
    if not np.isfinite(report.payload_bytes).any():
        print("Driver record sizes were not recorded in this capture.")
    if report.capture_error:
        print(f"Capture stopped early: {report.capture_error}", file=sys.stderr)
    return not report.capture_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver-dir", type=Path, default=DEFAULT_DRIVER,
                        help="Override the bundled ams OSRAM Python driver directory")
    parser.add_argument("--mode", choices=MODES, default="8x8", help="Capture mode (default: 8x8 high accuracy)")
    parser.add_argument("--data", choices=("distance", "histogram"), default="histogram",
                        help="Read distance results only or include histograms (default)")
    parser.add_argument("--transfer-report", action="store_true",
                        help="Print transfer statistics after capture")
    parser.add_argument("--no-progress", action="store_true",
                        help="Suppress per-frame capture progress for transfer benchmarks")
    parser.add_argument("--frames", type=int, default=1, help="Number of complete measurements to save")
    parser.add_argument("--period-ms", type=int, help="Measurement period (default: 300 ms, 3000 ms for 32x32 and 48x32)")
    parser.add_argument("--iterations", type=int, default=500, help="Firmware iteration setting in kilopulses")
    parser.add_argument("--timeout", type=float, default=5.0, help="Seconds to wait for a driver frame")
    parser.add_argument("--output", type=Path, help="NPZ filename in today's output folder")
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
        suffix = "_distance" if args.data == "distance" else ""
        filename = args.output if args.output is not None else Path(f"tmf8829_{args.mode}{suffix}.npz")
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
        if args.data == "histogram" and (args.temporal or not args.transfer_report) and (
            not (0 <= row < rows and 0 <= col < columns)
            or (args.frame is not None and not -args.frames <= args.frame < args.frames)
        ):
            parser.error("--zone or --frame is outside the requested capture")

    try:
        if args.input is not None:
            path = resolve_input(args.input)
            with np.load(path, allow_pickle=False) as data:
                distance_only = str(data.get("data_kind", "")) == "distance"
        else:
            path = capture(args, daily_output_dir() / filename.name, show_progress=not args.no_progress)
            distance_only = args.data == "distance"

        capture_complete = True
        if args.transfer_report or distance_only:
            capture_complete = print_transfer(path)
            if distance_only or not args.temporal:
                return 0 if capture_complete else 1
        if args.temporal:
            print("\nAnalyzing capture timing..." if args.transfer_report else "[5/5] Analyzing capture timing...",
                  flush=True)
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
    return 0 if capture_complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
