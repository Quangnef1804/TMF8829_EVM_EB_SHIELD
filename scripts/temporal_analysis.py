"""Print temporal measurements from a saved TMF8829 capture."""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.capture_io import resolve_input
from src.temporal_analysis import (
    LIGHT_SPEED_MM_PER_PS,
    OffsetComparison,
    analyze_capture,
    error_metrics,
    evaluate_calibration,
)


PS_PER_NS = 1000


def measurement(value, unit="", digits=3):
    return f"{value:.{digits}f}{unit}" if np.isfinite(value) else "n/a"


def average(values, unit=""):
    valid = values[np.isfinite(values)]
    if not valid.size:
        return "n/a"
    mean = measurement(valid.mean(), unit)
    spread = f" (SD {measurement(valid.std(ddof=1), unit)})" if valid.size > 1 else ""
    return mean + spread


def measurement_ps(value_ns):
    return measurement(value_ns * PS_PER_NS, " ps")


def average_ps(values_ns):
    return average(values_ns * PS_PER_NS, " ps")


def print_temporal(path, *, zone=(3, 3), frame=None, per_frame=False, raw=False,
                   bin_width_ps=None, zero_bin=None, reference_mm=None, peak_window=None):
    report = analyze_capture(path, zone=zone, frame=frame, raw=raw, bin_width_ps=bin_width_ps,
                             zero_bin=zero_bin, reference_mm=reference_mm, peak_window=peak_window)
    timing = report.timing
    frames = len(report.frame_indices)
    bin_range_mm = report.bin_width_ps * LIGHT_SPEED_MM_PER_PS / 2
    fwhm_ps = report.fwhm_bins * report.bin_width_ps

    print(f"TMF8829 temporal analysis | {report.mode} | zone [{zone[0]}, {zone[1]}]")
    print(f"Capture: {path}")
    print(f"Frames analyzed: {frames}")
    print(f"Histogram bin width: {measurement(report.bin_width_ps, ' ps/bin')}")
    print(f"Nominal range spacing per bin: {measurement(bin_range_mm, ' mm')}")
    print(f"Histogram zero bin: {measurement(report.zero_bin)}")
    if reference_mm is not None:
        print(f"Theoretical round-trip ToF: {measurement_ps(timing.theoretical_tof_ns)}")

    if frames > 1 and not per_frame:
        print("\nHistogram peaks across frames")
        print(f"  Detected frames: {np.isfinite(timing.peak_bin).sum()}/{frames}")
        print(f"  Peak position: {average(timing.peak_bin, ' bins')}")
        print(f"  Peak time on bin axis: {average_ps(timing.peak_axis_ns)}")
        print(f"  Calibrated histogram ToF: {average_ps(timing.histogram_tof_ns)}")
        print(f"  Peak FWHM: {average(report.fwhm_bins, ' bins')} / {average(fwhm_ps, ' ps')}")
        if reference_mm is not None:
            print(f"  Histogram ToF error: {average_ps(timing.histogram_error_ns)}")
        print("\nFirmware returns across frames")
        for slot, distances in enumerate(report.firmware_mm.T, start=1):
            print(f"  Peak {slot}: {np.isfinite(distances).sum()}/{frames} frames"
                  f" | distance {average(distances, ' mm')}"
                  f" | equivalent ToF {average_ps(timing.firmware_tof_ns[:, slot - 1])}")
            if reference_mm is not None:
                print(f"    ToF error: {average_ps(timing.firmware_error_ns[:, slot - 1])}")
        if report.firmware_mm.shape[1] == 0:
            print("  n/a")
    else:
        for index, saved_frame in enumerate(report.frame_indices):
            print(f"\nFrame {saved_frame}")
            print(f"  Histogram peak: {measurement(timing.peak_bin[index], ' bin', 0)}"
                  f" | axis time {measurement_ps(timing.peak_axis_ns[index])}"
                  f" | calibrated ToF {measurement_ps(timing.histogram_tof_ns[index])}")
            print(f"  Peak FWHM: {measurement(report.fwhm_bins[index], ' bins')}"
                  f" / {measurement(fwhm_ps[index], ' ps')}")
            if reference_mm is not None:
                print(f"  Histogram ToF error: {measurement_ps(timing.histogram_error_ns[index])}")
            for slot, distance in enumerate(report.firmware_mm[index], start=1):
                error = (f" | ToF error {measurement_ps(timing.firmware_error_ns[index, slot - 1])}"
                         if reference_mm is not None else "")
                print(f"  Firmware peak {slot}: {measurement(distance, ' mm', 2)}"
                      f" | equivalent ToF {measurement_ps(timing.firmware_tof_ns[index, slot - 1])}{error}")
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


def _print_comparison(title: str, result: OffsetComparison, unit: str, calibration_frames: int, *, scale=1):
    before = error_metrics(result.before, result.reference)
    after = error_metrics(result.after, result.reference)
    frames = result.before.size
    print(f"\n{title}")
    print(f"  Offset learned: {measurement(result.offset * scale, ' ' + unit)}"
          f" | calibration frames used: {result.fit_count}/{calibration_frames}")
    print(f"  {'Metric':25} {'Before':>12} {'After':>12}")
    print(f"  {'Frames used':25} {f'{before.count}/{frames}':>12} {f'{after.count}/{frames}':>12}")
    metrics = (
        ("Mean", before.mean, after.mean),
        ("Bias", before.bias, after.bias),
        ("MAE", before.mae, after.mae),
        ("RMSE", before.rmse, after.rmse),
        ("SD across frames", before.sd, after.sd),
        ("95th pct absolute error", before.p95_absolute_error, after.p95_absolute_error),
    )
    for name, raw, corrected in metrics:
        print(f"  {f'{name} ({unit})':25} {measurement(raw * scale):>12} {measurement(corrected * scale):>12}")


def print_calibration(calibration_path, validation_path, *, calibration_mm, reference_mm, zone, frame,
                      per_frame, raw, bin_width_ps, zero_bin, firmware_return, calibration_peak_window,
                      peak_window):
    result = evaluate_calibration(calibration_path, validation_path, calibration_mm=calibration_mm,
                                  reference_mm=reference_mm, zone=zone, frame=frame, raw=raw,
                                  bin_width_ps=bin_width_ps, zero_bin=zero_bin, firmware_return=firmware_return,
                                  calibration_peak_window=calibration_peak_window, peak_window=peak_window)
    calibration, validation = result.calibration, result.validation
    print(f"TMF8829 calibration evaluation | {validation.mode} | zone [{zone[0]}, {zone[1]}]")
    print(f"Calibration: {calibration_path.resolve()} | reference {calibration_mm:g} mm")
    print(f"Validation:  {validation_path.resolve()} | reference {reference_mm:g} mm")
    print(f"Validation theoretical round-trip ToF: {measurement_ps(result.histogram.reference)}")
    print(f"Firmware selection: {'one valid return per frame' if firmware_return is None else f'return {firmware_return}'}")
    _print_comparison("Firmware distance", result.firmware, "mm", calibration.frame_indices.size)
    if not result.firmware.fit_count:
        print("  Firmware correction unavailable. Check the calibration capture and return selection.")

    baseline = ("saved or supplied histogram zero" if np.isfinite(validation.zero_bin) else
                "bin 0 histogram axis (an uncalibrated time reference)")
    _print_comparison("Histogram timing", result.histogram, "ps", calibration.frame_indices.size, scale=PS_PER_NS)
    print(f"  Before uses the {baseline}.")
    if result.histogram_issue:
        print(f"  Histogram correction unavailable. {result.histogram_issue}")
    elif not result.histogram.fit_count:
        print("  Histogram correction unavailable. No unambiguous calibration peak with the current selection.")
    else:
        learned_zero = result.histogram.offset * PS_PER_NS / validation.bin_width_ps
        print(f"  After uses the learned zero at bin {measurement(learned_zero)}.")

    if firmware_return is None:
        multi_cal = int((np.isfinite(calibration.firmware_mm).sum(axis=1) > 1).sum())
        multi_val = int((np.isfinite(validation.firmware_mm).sum(axis=1) > 1).sum())
        print(f"\nFrames skipped with multiple firmware returns: calibration {multi_cal}, validation {multi_val}")
    print(f"Frames skipped with multiple histogram peaks: calibration {int((calibration.peak_count > 1).sum())},"
          f" validation {int((validation.peak_count > 1).sum())}")

    if per_frame or frame is not None:
        print("\nSigned errors per validation frame")
        print(f"  {'Frame':>6} {'Distance before (mm)':>20} {'Distance after (mm)':>20}"
              f" {'Timing before (ps)':>19} {'Timing after (ps)':>18}")
        for index, saved_frame in enumerate(validation.frame_indices):
            firmware_before = measurement(result.firmware.before[index] - result.firmware.reference)
            firmware_after = measurement(result.firmware.after[index] - result.firmware.reference)
            histogram_before = measurement((result.histogram.before[index] - result.histogram.reference) * PS_PER_NS)
            histogram_after = measurement((result.histogram.after[index] - result.histogram.reference) * PS_PER_NS)
            print(f"  {saved_frame:>6} {firmware_before:>20} {firmware_after:>20}"
                  f" {histogram_before:>19} {histogram_after:>18}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Raw capture NPZ")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), default=(3, 3))
    parser.add_argument("--frame", type=int, help="Select one saved frame (default: analyze all)")
    parser.add_argument("--per-frame", action="store_true", help="Print individual results for all selected frames")
    parser.add_argument("--raw", action="store_true", help="Use the native histogram bins")
    parser.add_argument("--bin-width-ps", type=float, help="Known bin width in picoseconds for the selected bins")
    parser.add_argument("--zero-bin", type=float, help="Previously calibrated zero for the selected bins")
    parser.add_argument("--reference-mm", type=float, help="Measured distance for --input, in millimeters")
    parser.add_argument("--calibration", type=Path, help="Separate calibration capture NPZ")
    parser.add_argument("--calibration-mm", type=float, help="Measured distance for --calibration, in millimeters")
    parser.add_argument("--firmware-return", type=int, metavar="SLOT",
                        help="Use the same one-based firmware return slot in both captures")
    parser.add_argument("--peak-window", nargs=2, type=int, metavar=("START", "STOP"),
                        help="Search histogram peaks in [START, STOP) for --input")
    parser.add_argument("--calibration-peak-window", nargs=2, type=int, metavar=("START", "STOP"),
                        help="Search histogram peaks in [START, STOP) for --calibration")
    args = parser.parse_args()
    for key in ("bin_width_ps", "reference_mm", "calibration_mm"):
        value = getattr(args, key)
        if value is not None and (not np.isfinite(value) or value <= 0):
            parser.error(f"--{key.replace('_', '-')} must be positive and finite")
    if args.zero_bin is not None and not np.isfinite(args.zero_bin):
        parser.error("--zero-bin must be finite")
    if args.calibration is not None:
        if args.calibration_mm is None or args.reference_mm is None:
            parser.error("--calibration requires both --calibration-mm and --reference-mm")
    elif any(value is not None for value in (args.calibration_mm, args.firmware_return, args.calibration_peak_window)):
        parser.error("--calibration-mm, --firmware-return and --calibration-peak-window require --calibration")
    if args.firmware_return is not None and args.firmware_return < 1:
        parser.error("--firmware-return must be a positive slot number")
    try:
        path = resolve_input(args.input)
        options = dict(zone=args.zone, frame=args.frame, per_frame=args.per_frame, raw=args.raw,
                       bin_width_ps=args.bin_width_ps, zero_bin=args.zero_bin,
                       reference_mm=args.reference_mm, peak_window=args.peak_window)
        if args.calibration is None:
            print_temporal(path, **options)
        else:
            print_calibration(resolve_input(args.calibration), path, calibration_mm=args.calibration_mm,
                              firmware_return=args.firmware_return,
                              calibration_peak_window=args.calibration_peak_window, **options)
    except (OSError, ValueError, KeyError, ImportError) as error:
        print(f"TMF8829 temporal analysis: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
