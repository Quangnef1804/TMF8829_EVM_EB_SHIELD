"""Capture TMF8829 EVM Shield histograms through the ams OSRAM USB/SPI driver.

The driver defaults to drivers/tmf8829_driver_python in this project.
Captures go to outputs/YYYYMMDD in Japan Standard Time. Use --input to inspect a
saved NPZ without connecting the board.
"""

import argparse
import ctypes
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

if __package__:
    from .histogram_analysis import PROJECT_ROOT, daily_output_dir, inspect_npz, resolve_input
else:
    from histogram_analysis import PROJECT_ROOT, daily_output_dir, inspect_npz, resolve_input


# Mode names use column x row order. The values are exported bins per zone.
MODES = {"8x8": 256, "16x16": 64, "32x32": 64, "48x32": 64}
DEFAULT_DRIVER = PROJECT_ROOT / "drivers" / "tmf8829_driver_python"
PEAK_COUNT = 2
BASE_BIN_PS = 200
LIGHT_SPEED_MM_PER_PS = 0.299792458


def load_driver(driver_dir):
    source = driver_dir.expanduser().resolve() / "tmf8829"
    firmware = source / "hex" / "tmf8829_application.hex"
    if not (source / "tmf8829_conv.py").is_file() or not firmware.is_file():
        raise FileNotFoundError(f"Set --driver-dir to the official Python driver repository: {driver_dir}")
    sys.path.insert(0, str(source))
    try:
        from aos_com.h5_com import isAmsEvmH5Available
        from tmf8829_application_defines import TMF8829_FPM_MASK, tmf8829FrameHeader
        from tmf8829_application_registers import Tmf8829_application_registers
        from tmf8829_config_page import Tmf8829_config_page
        from tmf8829_conv import createTmf8829
    except ImportError as error:
        raise RuntimeError(f"Install the project requirements first ({error}).") from error

    if not isAmsEvmH5Available():
        raise RuntimeError("TMF8829 EVM USB bridge not found. Connect the shield directly by USB.")
    return (createTmf8829(use_spi=True), firmware, tmf8829FrameHeader, TMF8829_FPM_MASK,
            Tmf8829_application_registers, Tmf8829_config_page)


def grid_shape(mode):
    columns, rows = map(int, mode.split("x"))
    return rows, columns


def configure_sensor(app, mode, period_ms, iterations, app_regs, config_regs):
    commands = app_regs.TMF8829_CMD_STAT._cmd_stat
    preset_name = "_CMD_LOAD_CFG_8X8_HIGH_ACCURACY" if mode == "8x8" else f"_CMD_LOAD_CFG_{mode.upper()}"
    preset = getattr(commands, preset_name)
    app.preConfigure(preset)
    app.configure(period=period_ms, iterations=iterations, histograms=1, publish=0, dual_mode=0, nr_peaks=PEAK_COUNT)
    config = app.loadConfig()
    if (app.pixelRows(app.cfg_fpMode), app.pixelColumns(app.cfg_fpMode)) != grid_shape(mode):
        raise RuntimeError(f"The device did not apply the requested {mode} focal plane mode.")
    if app.cfg_histograms != 1 or app.cfg_dualMode or app.cfg_refFrame:
        raise RuntimeError("The device did not apply single-mode raw histogram output.")

    config_start = config_regs.TMF8829_CFG_PERIOD_MS_LSB.addr
    bin_reg = config_regs.TMF8829_BIN_SHIFT
    ref_bin_reg = config_regs.TMF8829_REF_BIN_SHIFT
    bin_shift = config[bin_reg.addr - config_start] & bin_reg._bin_shift.mask
    ref_bin_shift = config[ref_bin_reg.addr - config_start] & ref_bin_reg._ref_bin_shift.mask
    return BASE_BIN_PS * (1 << bin_shift), BASE_BIN_PS * (1 << ref_bin_shift)


def decode_measurement(app, header_type, mode_mask, results, histograms, mode, *,
                       fp_mode=None, peak_count=PEAK_COUNT):
    rows, columns = grid_shape(mode)
    exported_bins = MODES[mode]
    if fp_mode is None:
        fp_mode = app.cfg_fpMode
    expected_results = 2 if fp_mode > app.FP_MODE_16x16 else 1
    expected_histograms = app.numberOfHistogramFramesPerMeasurement(fp_mode)
    if len(results) != expected_results or len(histograms) != expected_histograms:
        raise ValueError(f"Incomplete measurement: got {len(results)} result and {len(histograms)} histogram records.")

    offset = app.PRE_HEADER_SIZE
    histogram_headers = [header_type.from_buffer_copy(frame, offset) for frame in histograms]
    result_headers = [header_type.from_buffer_copy(frame, offset) for frame in results]
    if (any((header.id & mode_mask) != fp_mode for header in histogram_headers + result_headers)
            or [header.layout for header in histogram_headers] != list(range(expected_histograms))
            or [(header.layout & app.RESULT_FRAME_SUBIDX_MASK) >> app.RESULT_FRAME_SUBIDX_SHIFT
                for header in result_headers] != list(range(expected_results))):
        raise ValueError("Measurement contains unexpected modes or sub-frame indices.")

    # Each group of histogram records arrives before its corresponding result record.
    histograms_per_result = expected_histograms // expected_results
    ordered_numbers = []
    for index, header in enumerate(result_headers):
        start = index * histograms_per_result
        group = histogram_headers[start:start + histograms_per_result]
        ordered_numbers.extend(item.fNumber for item in group)
        ordered_numbers.append(header.fNumber)
    if any((first + 1) % (1 << 32) != second for first, second in zip(ordered_numbers, ordered_numbers[1:])):
        raise ValueError(f"Histogram/result records are misaligned: frame numbers {ordered_numbers}.")

    reference, zones = app.getAllHistogramResults(histograms)
    if len(reference) != 4 * expected_histograms or len(zones) != rows or any(len(row) != columns for row in zones):
        raise ValueError("The driver returned an incomplete histogram grid.")
    raw_voxel = np.array([[list(zone.bin) for zone in row] for row in zones], dtype=np.uint32)
    calib = np.array([list(histogram.bin) for histogram in reference], dtype=np.uint32)
    raw_bins = app.binsPerHistograms(fp_mode)
    if raw_voxel.shape != (rows, columns, raw_bins) or calib.shape != (4 * expected_histograms, 64):
        raise ValueError(f"Unexpected histogram shapes: voxel {raw_voxel.shape}, reference {calib.shape}.")
    if not 0 < exported_bins <= raw_bins or raw_bins % exported_bins:
        raise ValueError(f"The requested {exported_bins} bins must divide {raw_bins} raw bins.")
    factor = raw_bins // exported_bins
    voxel = raw_voxel
    if factor > 1:
        voxel = raw_voxel.reshape(rows, columns, exported_bins, factor).sum(axis=-1, dtype=np.uint32)

    pixels = app.getFullPixelResult(results, toMM=True, deleteNone=False)
    if len(pixels) != rows or any(len(row) != columns for row in pixels):
        raise ValueError("The driver returned an incomplete distance grid.")
    distance = np.full((rows, columns, peak_count), np.nan, dtype=np.float32)
    snr_raw = np.full_like(distance, np.nan)
    for row, pixels_row in enumerate(pixels):
        for col, pixel in enumerate(pixels_row):
            for index, peak in enumerate(pixel["peaks"][:peak_count]):
                if peak["distance"] is not None and peak["distance"] > 0:
                    distance[row, col, index] = peak["distance"]
                    if peak["snr"] is not None:
                        snr_raw[row, col, index] = peak["snr"]

    measurement = dict(voxel=voxel, calib=calib, distance_mm=distance, snr_raw=snr_raw,
                       histogram_frame_numbers=np.array([header.fNumber for header in histogram_headers], dtype=np.uint32),
                       result_frame_number=np.uint32(result_headers[-1].fNumber))
    if expected_results > 1:
        measurement["result_frame_numbers"] = np.array([header.fNumber for header in result_headers], dtype=np.uint32)
    if factor > 1:
        measurement["voxel_raw"] = raw_voxel
    return measurement


def close_safely(operation):
    try:
        operation()
    except Exception as error:
        print(f"Cleanup warning ({operation.__name__}): {error}", file=sys.stderr)


def capture(args, output_path):
    print("[1/5] Connecting to the EVM shield via USB/SPI...", flush=True)
    app, firmware, header, mode_mask, app_regs, config_regs = load_driver(args.driver_dir)
    with ExitStack() as cleanup:
        if not app.open():
            raise RuntimeError("The USB/SPI bridge could not be opened.")
        cleanup.callback(close_safely, app.close)
        cleanup.callback(close_safely, app.disable)
        print(f"[2/5] Loading RAM firmware and configuring {args.mode}...", flush=True)
        if not app.enable(send_wake_up_sequence=True):
            raise RuntimeError("The device did not wake up.")
        app.forceBootmonitor()
        app.blCmdI2cOff()
        version = app.downloadAndStartApp(hex_file=str(firmware))
        serial_number = int.from_bytes(bytes(app.readSerialNumber()), "little")
        period_ms = args.period_ms if args.period_ms is not None else (300 if grid_shape(args.mode)[0] <= 16 else 3000)
        bin_ps, ref_bin_ps = configure_sensor(app, args.mode, period_ms, args.iterations, app_regs, config_regs)
        factor = app.binsPerHistograms(app.cfg_fpMode) // MODES[args.mode]
        print(f"  Serial {serial_number:#010x}, firmware {'.'.join(map(str, version[1:]))}, {bin_ps} ps/raw bin.", flush=True)

        print(f"[3/5] Capturing {args.frames} complete measurement(s)...", flush=True)
        cleanup.callback(close_safely, app.stopMeasure)
        app.startMeasure()
        captures = []
        for index in range(args.frames):
            results, histograms, _ = app.readMeasurementFrames(timeout=args.timeout)
            captures.append(decode_measurement(app, header, mode_mask, results, histograms, args.mode))
            print(f"  Frame {index + 1}/{args.frames}, result #{captures[-1]['result_frame_number']}", flush=True)

    fields = {key: np.stack([item[key] for item in captures]) for key in captures[0]}
    fields.update(
        sensor="TMF8829", mode=args.mode, serial_number=np.uint32(serial_number),
        bin_width_ps=bin_ps * factor, bin_width_mm=bin_ps * factor * LIGHT_SPEED_MM_PER_PS / 2,
        raw_bin_width_ps=bin_ps, bin_merge_factor=factor, reference_bin_width_ps=ref_bin_ps,
        zero_bin=np.nan if args.zero_bin is None else args.zero_bin, period_ms=period_ms, iterations=args.iterations,
    )
    print(f"[4/5] Saving {output_path}...", flush=True)
    return write_npz(output_path, fields)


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
    parser.add_argument("--frame", type=int, default=-1, help="Frame index to inspect (default: last)")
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
        if not (0 <= row < rows and 0 <= col < columns and -args.frames <= args.frame < args.frames):
            parser.error("--zone or --frame is outside the requested capture")

    try:
        if args.input is not None:
            path = resolve_input(args.input)
        else:
            path = capture(args, daily_output_dir() / filename.name)
        print("[5/5] Inspecting the saved histogram...", flush=True)
        inspect_npz(path, frame=args.frame, zone=args.zone, zero_bin=args.zero_bin, no_plot=args.no_plot)
    except KeyboardInterrupt:
        print("Capture cancelled.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"TMF8829: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
