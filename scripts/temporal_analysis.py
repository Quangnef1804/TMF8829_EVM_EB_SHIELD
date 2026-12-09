"""Print temporal measurements from a saved TMF8829 capture."""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.histogram_analysis import resolve_input
from src.temporal_analysis import LIGHT_SPEED_MM_PER_PS, analyze_capture, bin_time_ns


def measurement(value, unit="", digits=3):
    return f"{value:.{digits}f}{unit}" if np.isfinite(value) else "n/a"


def average(values, unit=""):
    valid = values[np.isfinite(values)]
    if not valid.size:
        return "n/a"
    mean = measurement(valid.mean(), unit)
    spread = f" (SD {measurement(valid.std(ddof=1), unit)})" if valid.size > 1 else ""
    return mean + spread


def print_temporal(path, *, zone=(3, 3), frame=None, per_frame=False, raw=False,
                   bin_width_ps=None, zero_bin=None, reference_mm=None):
    report = analyze_capture(path, zone=zone, frame=frame, raw=raw, bin_width_ps=bin_width_ps,
                             zero_bin=zero_bin, reference_mm=reference_mm)
    timing = report.timing
    frames = len(report.frame_indices)
    bin_range_mm = report.bin_width_ps * LIGHT_SPEED_MM_PER_PS / 2
    fwhm_ns = bin_time_ns(report.fwhm_bins, report.bin_width_ps)

    print(f"TMF8829 temporal analysis | {report.mode} | zone [{zone[0]}, {zone[1]}]")
    print(f"Capture: {path}")
    print(f"Frames analyzed: {frames}")
    print(f"Histogram bin width: {measurement(report.bin_width_ps, ' ps')}")
    print(f"Nominal range spacing per bin: {measurement(bin_range_mm, ' mm')}")
    print(f"Histogram zero bin: {measurement(report.zero_bin)}")
    if reference_mm is not None:
        print(f"Theoretical round-trip ToF: {measurement(timing.theoretical_tof_ns, ' ns')}")

    if frames > 1 and not per_frame:
        print("\nHistogram peaks across frames")
        print(f"  Detected frames: {np.isfinite(timing.peak_bin).sum()}/{frames}")
        print(f"  Peak position: {average(timing.peak_bin, ' bins')}")
        print(f"  Peak time on bin axis: {average(timing.peak_axis_ns, ' ns')}")
        print(f"  Calibrated histogram ToF: {average(timing.histogram_tof_ns, ' ns')}")
        print(f"  Peak FWHM: {average(report.fwhm_bins, ' bins')} / {average(fwhm_ns, ' ns')}")
        if reference_mm is not None:
            print(f"  Histogram ToF error: {average(timing.histogram_error_ns, ' ns')}")
        print("\nFirmware returns across frames")
        for slot, distances in enumerate(report.firmware_mm.T, start=1):
            print(f"  Peak {slot}: {np.isfinite(distances).sum()}/{frames} frames"
                  f" | distance {average(distances, ' mm')}"
                  f" | equivalent ToF {average(timing.firmware_tof_ns[:, slot - 1], ' ns')}")
            if reference_mm is not None:
                print(f"    ToF error: {average(timing.firmware_error_ns[:, slot - 1], ' ns')}")
        if report.firmware_mm.shape[1] == 0:
            print("  n/a")
    else:
        for index, saved_frame in enumerate(report.frame_indices):
            print(f"\nFrame {saved_frame}")
            print(f"  Histogram peak: {measurement(timing.peak_bin[index], ' bin', 0)}"
                  f" | axis time {measurement(timing.peak_axis_ns[index], ' ns')}"
                  f" | calibrated ToF {measurement(timing.histogram_tof_ns[index], ' ns')}")
            print(f"  Peak FWHM: {measurement(report.fwhm_bins[index], ' bins')}"
                  f" / {measurement(fwhm_ns[index], ' ns')}")
            if reference_mm is not None:
                print(f"  Histogram ToF error: {measurement(timing.histogram_error_ns[index], ' ns')}")
            for slot, distance in enumerate(report.firmware_mm[index], start=1):
                error = (f" | ToF error {measurement(timing.firmware_error_ns[index, slot - 1], ' ns')}"
                         if reference_mm is not None else "")
                print(f"  Firmware peak {slot}: {measurement(distance, ' mm', 2)}"
                      f" | equivalent ToF {measurement(timing.firmware_tof_ns[index, slot - 1], ' ns')}{error}")
            if report.firmware_mm.shape[1] == 0:
                print("  Firmware returns: n/a")
            if per_frame and frames > 1:
                print(f"  Host frame interval: {measurement(report.intervals_ms[index], ' ms')}"
                      f" | decode time {measurement(report.decode_ms[index], ' ms')}")

    print("\nCapture timing")
    print(f"  Actual host FPS: {measurement(report.actual_fps, digits=2)}")
    print(f"  Host frame interval: {average(report.intervals_ms, ' ms')}")
    print(f"  Python decode time: {average(report.decode_ms, ' ms')}")
    missing = "n/a" if report.missing_frames is None else report.missing_frames
    print(f"  Estimated missing measurements: {missing}")
    if not np.isfinite(report.zero_bin):
        print("Histogram ToF requires a calibrated zero bin. Axis time uses bin 0 as its origin.")
    if not np.isfinite(report.bin_width_ps):
        print("This capture has no bin width. Supply a known width with --bin-width-ps.")
    if frames == 1:
        print("Frame rate, frame intervals, and missing measurements require at least two analyzed frames.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Raw capture NPZ")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, help="Select one saved frame (default: analyze all)")
    parser.add_argument("--per-frame", action="store_true", help="Print individual results for all selected frames")
    parser.add_argument("--raw", action="store_true", help="Use the native histogram bins")
    parser.add_argument("--bin-width-ps", type=float, help="Known bin width in picoseconds for the selected bins")
    parser.add_argument("--zero-bin", type=float, help="Previously calibrated zero for the selected bins")
    parser.add_argument("--reference-mm", type=float, help="Optional measured distance in millimeters")
    args = parser.parse_args()
    for key in ("bin_width_ps", "reference_mm"):
        value = getattr(args, key)
        if value is not None and (not np.isfinite(value) or value <= 0):
            parser.error(f"--{key.replace('_', '-')} must be positive and finite")
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")
    try:
        print_temporal(resolve_input(args.input), zone=args.zone, frame=args.frame, per_frame=args.per_frame,
                       raw=args.raw, bin_width_ps=args.bin_width_ps, zero_bin=args.zero_bin,
                       reference_mm=args.reference_mm)
    except (OSError, ValueError, KeyError, ImportError) as error:
        print(f"TMF8829 temporal analysis: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
