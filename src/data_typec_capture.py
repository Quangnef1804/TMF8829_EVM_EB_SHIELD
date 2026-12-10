"""Capture TMF8829 EVM Shield measurements through the ams OSRAM USB/SPI driver.

The driver defaults to drivers/tmf8829_driver_python in this project.
Captures go to outputs/YYYYMMDD in Japan Standard Time. Use --input to inspect a
saved NPZ without connecting the board.
"""

import sys
import time
from contextlib import ExitStack
from pathlib import Path

import numpy as np

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.capture_io import PROJECT_ROOT, write_npz
from src.temporal_analysis import LIGHT_SPEED_MM_PER_PS


# Mode names use column x row order. The values are exported bins per zone.
MODES = {"8x8": 256, "16x16": 64, "32x32": 64, "48x32": 64}
DEFAULT_DRIVER = PROJECT_ROOT / "drivers" / "tmf8829_driver_python"
PEAK_COUNT = 2
# Nominal widths in ps for BIN_SHIFT codes 0 through 3 (DS001140, Table 68).
# https://look.ams-osram.com/m/4215c1ea1a30e283/original/TMF8829-Time-of-flight-sensor.pdf#page=67
NOMINAL_BIN_WIDTHS_PS = (200, 400, 800, 1600)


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


def configure_sensor(app, mode, period_ms, iterations, app_regs, config_regs, *, include_histograms=True):
    commands = app_regs.TMF8829_CMD_STAT._cmd_stat
    preset_name = "_CMD_LOAD_CFG_8X8_HIGH_ACCURACY" if mode == "8x8" else f"_CMD_LOAD_CFG_{mode.upper()}"
    preset = getattr(commands, preset_name)
    app.preConfigure(preset)
    app.configure(period=period_ms, iterations=iterations, histograms=int(include_histograms), publish=0,
                  dual_mode=0, nr_peaks=PEAK_COUNT)
    config = app.loadConfig()
    if (app.pixelRows(app.cfg_fpMode), app.pixelColumns(app.cfg_fpMode)) != grid_shape(mode):
        raise RuntimeError(f"The device did not apply the requested {mode} focal plane mode.")
    if app.cfg_histograms != int(include_histograms) or app.cfg_dualMode or app.cfg_refFrame:
        raise RuntimeError("The device did not apply the requested single-range data output.")

    config_start = config_regs.TMF8829_CFG_PERIOD_MS_LSB.addr
    bin_reg = config_regs.TMF8829_BIN_SHIFT
    ref_bin_reg = config_regs.TMF8829_REF_BIN_SHIFT
    bin_shift = config[bin_reg.addr - config_start] & bin_reg._bin_shift.mask
    ref_bin_shift = config[ref_bin_reg.addr - config_start] & ref_bin_reg._ref_bin_shift.mask
    return NOMINAL_BIN_WIDTHS_PS[bin_shift], NOMINAL_BIN_WIDTHS_PS[ref_bin_shift]


def decode_measurement(app, header_type, mode_mask, results, histograms, mode, *,
                       fp_mode=None, peak_count=PEAK_COUNT, include_histograms=True):
    rows, columns = grid_shape(mode)
    if fp_mode is None:
        fp_mode = app.cfg_fpMode
    expected_results = 2 if fp_mode > app.FP_MODE_16x16 else 1
    expected_histograms = app.numberOfHistogramFramesPerMeasurement(fp_mode) if include_histograms else 0
    if len(results) != expected_results or len(histograms) != expected_histograms:
        raise ValueError(f"Incomplete measurement: got {len(results)} result and {len(histograms)} histogram records.")

    offset = app.PRE_HEADER_SIZE
    histogram_headers = [header_type.from_buffer_copy(frame, offset) for frame in histograms]
    result_headers = [header_type.from_buffer_copy(frame, offset) for frame in results]
    result_sub_indices = [
        (header.layout & app.RESULT_FRAME_SUBIDX_MASK) >> app.RESULT_FRAME_SUBIDX_SHIFT
        for header in result_headers
    ]
    expected_sub_indices = list(range(expected_results))
    records_error = ""
    if (any((header.id & mode_mask) != fp_mode for header in histogram_headers + result_headers)
            or [header.layout for header in histogram_headers] != list(range(expected_histograms))
            or result_sub_indices != expected_sub_indices):
        records_error = "Measurement contains unexpected modes or sub-frame indices."

    # Each group of histogram records arrives before its corresponding result record.
    histograms_per_result = expected_histograms // expected_results
    ordered_numbers = []
    for index, header in enumerate(result_headers):
        start = index * histograms_per_result
        group = histogram_headers[start:start + histograms_per_result]
        ordered_numbers.extend(item.fNumber for item in group)
        ordered_numbers.append(header.fNumber)
    if not records_error and any(
        (first + 1) % (1 << 32) != second for first, second in zip(ordered_numbers, ordered_numbers[1:])
    ):
        records_error = f"Measurement records are misaligned: frame numbers {ordered_numbers}."

    if records_error:
        if mode == "48x32" and not include_histograms:
            record_details = [
                f"  Expected mode={fp_mode:#04x}, sub-frame indices={expected_sub_indices}."
            ]
            for position, (header, sub_index) in enumerate(zip(result_headers, result_sub_indices), start=1):
                record_details.append(
                    f"  Rejected result {position}: mode={header.id & mode_mask:#04x}, "
                    f"sub-frame index={sub_index}, frame counter={header.fNumber}."
                )
            records_error += "\n" + "\n".join(record_details)
        raise ValueError(records_error)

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

    measurement = dict(distance_mm=distance, snr_raw=snr_raw,
                       histogram_frame_numbers=np.array([header.fNumber for header in histogram_headers], dtype=np.uint32),
                       result_frame_number=np.uint32(result_headers[-1].fNumber))
    if expected_results > 1:
        measurement["result_frame_numbers"] = np.array([header.fNumber for header in result_headers], dtype=np.uint32)
    if include_histograms:
        measurement.update(_decode_histograms(app, histograms, fp_mode, rows, columns, MODES[mode]))
    return measurement


def _decode_histograms(app, histograms, fp_mode, rows, columns, exported_bins):
    """Decode and preserve native histograms alongside rebinned output."""
    reference, zones = app.getAllHistogramResults(histograms)
    if len(reference) != 4 * len(histograms) or len(zones) != rows or any(len(row) != columns for row in zones):
        raise ValueError("The driver returned an incomplete histogram grid.")
    raw_voxel = np.array([[list(zone.bin) for zone in row] for row in zones], dtype=np.uint32)
    calib = np.array([list(histogram.bin) for histogram in reference], dtype=np.uint32)
    raw_bins = app.binsPerHistograms(fp_mode)
    if raw_voxel.shape != (rows, columns, raw_bins) or calib.shape != (4 * len(histograms), 64):
        raise ValueError(f"Unexpected histogram shapes: voxel {raw_voxel.shape}, reference {calib.shape}.")
    if not 0 < exported_bins <= raw_bins or raw_bins % exported_bins:
        raise ValueError(f"The requested {exported_bins} bins must divide {raw_bins} raw bins.")
    factor = raw_bins // exported_bins
    voxel = raw_voxel
    if factor > 1:
        voxel = raw_voxel.reshape(rows, columns, exported_bins, factor).sum(axis=-1, dtype=np.uint32)
    measurement = dict(voxel=voxel, calib=calib)
    if factor > 1:
        measurement["voxel_raw"] = raw_voxel
    return measurement


def close_safely(operation):
    try:
        operation()
    except Exception as error:
        print(f"Cleanup warning ({operation.__name__}): {error}", file=sys.stderr)


def capture(args, output_path, *, show_progress: bool = True):
    include_histograms = args.data == "histogram"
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
        bin_ps, ref_bin_ps = configure_sensor(app, args.mode, period_ms, args.iterations, app_regs, config_regs,
                                              include_histograms=include_histograms)
        print(f"  Serial {serial_number:#010x}, firmware {'.'.join(map(str, version[1:]))} | {args.data}.", flush=True)
        if include_histograms:
            factor = app.binsPerHistograms(app.cfg_fpMode) // MODES[args.mode]
            stored_bin_ps = bin_ps * factor
            print(f"  Nominal histogram bin width: {stored_bin_ps} ps (sensor bins: {bin_ps} ps).", flush=True)

        print(f"[3/5] Capturing {args.frames} complete measurement(s)...", flush=True)
        cleanup.callback(close_safely, app.stopMeasure)
        app.startMeasure()
        captures = []
        capture_error = ""
        for index in range(args.frames):
            try:
                results, histograms, reference = app.readMeasurementFrames(timeout=args.timeout)
                received = time.perf_counter_ns()
                received_unix = time.time_ns()
                frame = decode_measurement(app, header, mode_mask, results, histograms, args.mode,
                                           include_histograms=include_histograms)
            except Exception as error:
                if not args.transfer_report:
                    raise
                capture_error = str(error) or type(error).__name__
                if not captures:
                    raise RuntimeError(f"Received 0/{args.frames} complete measurements. {capture_error}") from error
                break
            frame["decode_duration_ns"] = np.int64(time.perf_counter_ns() - received)
            frame["received_unix_ns"] = np.int64(received_unix)
            frame["received_monotonic_ns"] = np.int64(received)
            frame["result_bytes"] = np.int64(sum(map(len, results)))
            frame["histogram_bytes"] = np.int64(sum(map(len, histograms)))
            frame["reference_bytes"] = np.int64(sum(map(len, reference)))
            captures.append(frame)
            if show_progress:
                print(f"  Frame {index + 1}/{args.frames}, result #{frame['result_frame_number']}", flush=True)

    fields = {key: np.stack([item[key] for item in captures]) for key in captures[0]}
    fields.update(sensor="TMF8829", mode=args.mode, serial_number=np.uint32(serial_number), data_kind=args.data,
                  period_ms=period_ms, iterations=args.iterations, objects=PEAK_COUNT, requested_frames=args.frames,
                  capture_error=capture_error)
    if include_histograms:
        fields.update(bin_width_ps=stored_bin_ps, bin_width_mm=stored_bin_ps * LIGHT_SPEED_MM_PER_PS / 2,
                      raw_bin_width_ps=bin_ps, bin_merge_factor=factor, reference_bin_width_ps=ref_bin_ps,
                      zero_bin=np.nan if args.zero_bin is None else args.zero_bin)
    print(f"[4/5] Saving {output_path}...", flush=True)
    return write_npz(output_path, fields)


if __name__ == "__main__":
    from scripts.capture import main

    raise SystemExit(main())
