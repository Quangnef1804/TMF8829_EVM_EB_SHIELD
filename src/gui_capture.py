"""View or record TMF8829 histograms while the official desktop GUI controls the Shield."""

import argparse
import ctypes
import math
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import zmq

if __package__:
    from .data_typec_capture import DEFAULT_DRIVER, LIGHT_SPEED_MM_PER_PS, decode_measurement, write_npz
    from .histogram_analysis import daily_output_dir, describe_histogram_bin
else:
    from data_typec_capture import DEFAULT_DRIVER, LIGHT_SPEED_MM_PER_PS, decode_measurement, write_npz
    from histogram_analysis import daily_output_dir, describe_histogram_bin


def decode_packet(packet):
    from tmf8829_application_common import Tmf8829AppCommon as decoder
    from tmf8829_application_defines import (
        TMF8829_FPM_MASK, TMF8829_FRAME_ABORTED, TMF8829_FRAME_VALID, tmf8829FrameFooter, tmf8829FrameHeader,
    )
    from zeromq.tmf8829_host_com_reg import (
        TMF8829_ZEROMQ_PROTOCOL_MAGIC_NUMBER, TMF8829_ZEROMQ_PROTOCOL_VERSION, tmf8829ContainerFrameHeader,
    )

    size = ctypes.sizeof(tmf8829ContainerFrameHeader)
    container = tmf8829ContainerFrameHeader.from_buffer_copy(packet)
    if (container.magicNumber != TMF8829_ZEROMQ_PROTOCOL_MAGIC_NUMBER
            or container.protocolVersion != TMF8829_ZEROMQ_PROTOCOL_VERSION
            or container.payload != len(packet) - 8):
        raise ValueError("Invalid ZeroMQ container header or payload length.")

    results, histograms, reference = decoder.getFramesFromMeasurementResult(packet[size:])
    if not results or not histograms:
        raise ValueError("The stream has no raw histogram measurement. Enable raw histogram output in the GUI.")
    if size + sum(map(len, results + histograms + reference)) != len(packet):
        raise ValueError("Unexpected records in the ZeroMQ packet.")

    first = tmf8829FrameHeader.from_buffer_copy(results[0], decoder.PRE_HEADER_SIZE)
    fp_mode = first.id & TMF8829_FPM_MASK
    if fp_mode not in (
        decoder.FP_MODE_8x8A, decoder.FP_MODE_8x8B, decoder.FP_MODE_16x16,
        decoder.FP_MODE_32x32, decoder.FP_MODE_32x32s, decoder.FP_MODE_48x32,
    ):
        raise ValueError(f"Unsupported GUI focal plane mode {fp_mode}.")
    mode = f"{decoder.pixelColumns(fp_mode)}x{decoder.pixelRows(fp_mode)}"
    if len(histograms) == 2 * decoder.numberOfHistogramFramesPerMeasurement(fp_mode):
        raise ValueError("Select a single range mode in the GUI for histogram capture.")

    layout = first.layout & ~decoder.RESULT_FRAME_SUBIDX_MASK
    peak_count = layout & 0x07  # Number of peaks encoded in the result frame layout
    if not 1 <= peak_count <= 4:
        raise ValueError("The GUI must report 1 to 4 distance peaks per zone.")

    footer_size = ctypes.sizeof(tmf8829FrameFooter)
    overhead = decoder.PRE_HEADER_SIZE + ctypes.sizeof(tmf8829FrameHeader) + footer_size
    result_size = decoder.resultFrameDataSize(fp_mode, layout) + overhead
    histogram_size = decoder.histogramFrameDataSize(fp_mode) + overhead
    if any(len(frame) != result_size for frame in results) or any(len(frame) != histogram_size for frame in histograms):
        raise ValueError("Invalid histogram or result record length.")
    for frame in results + histograms:
        footer = tmf8829FrameFooter.from_buffer_copy(frame, len(frame) - footer_size)
        if not footer.frameStatus & TMF8829_FRAME_VALID or footer.frameStatus & TMF8829_FRAME_ABORTED:
            raise ValueError("The sensor marked a measurement record invalid or aborted.")
    layouts = [tmf8829FrameHeader.from_buffer_copy(frame, decoder.PRE_HEADER_SIZE).layout for frame in results]
    if any((item & ~decoder.RESULT_FRAME_SUBIDX_MASK) != layout for item in layouts):
        raise ValueError("Result sub-frames have different formats.")

    measurement = decode_measurement(
        decoder, tmf8829FrameHeader, TMF8829_FPM_MASK, results, histograms, mode,
        fp_mode=fp_mode, peak_count=peak_count,
    )
    return measurement, (container.deviceSerialNumber, fp_mode, mode, layout)


@contextmanager
def subscribe(driver_dir, *, latest_only=False):
    driver = driver_dir.expanduser().resolve() / "tmf8829"
    if not (driver / "zeromq" / "tmf8829_host_com_reg.py").is_file():
        raise FileNotFoundError("Install the official driver with drivers/setup_drivers.py or pass --driver-dir.")
    sys.path.insert(0, str(driver))
    from zeromq.tmf8829_host_com_reg import TMF8829_ZEROMQ_RESULT_SERVER_ADDR

    with zmq.Context() as context, context.socket(zmq.SUB) as subscriber:
        if latest_only:
            subscriber.setsockopt(zmq.CONFLATE, 1)  # The vendor publishes each measurement as a single message.
        subscriber.setsockopt(zmq.SUBSCRIBE, b"")
        subscriber.connect(TMF8829_ZEROMQ_RESULT_SERVER_ADDR)
        print("Listening for histograms. Select a single range mode, open Histograms and turn on Run in the desktop GUI.",
              flush=True)
        yield subscriber


def record(args):
    captured = []
    settings = None
    with subscribe(args.driver_dir) as subscriber:
        for index in range(args.frames):
            deadline = time.monotonic() + args.timeout
            reason = "No packets received. Check the vendor server and turn on Run in the GUI."
            while (remaining := deadline - time.monotonic()) > 0:
                if not subscriber.poll(math.ceil(remaining * 1000), zmq.POLLIN):
                    break
                packet = subscriber.recv()
                received = time.time_ns()
                try:
                    frame, frame_settings = decode_packet(packet)
                except (ValueError, IndexError) as error:
                    reason = str(error)
                    continue
                if settings is not None and frame_settings != settings:
                    raise ValueError("The sensor, focal plane or result format changed. Record each configuration separately.")
                settings = frame_settings
                frame["received_unix_ns"] = np.int64(received)
                captured.append(frame)
                print(f"  Frame {index + 1}/{args.frames} ({settings[2]}), result #{frame['result_frame_number']}",
                      flush=True)
                break
            if len(captured) <= index:
                raise TimeoutError(f"Timed out waiting for a complete frame ({len(captured)}/{args.frames}). {reason}")

    serial, fp_mode, mode, layout = settings
    fields = {key: np.stack([frame[key] for frame in captured]) for key in captured[0]}
    factor = captured[0].get("voxel_raw", captured[0]["voxel"]).shape[-1] // fields["voxel"].shape[-1]
    raw_bin_width = np.nan if args.bin_width_ps is None else args.bin_width_ps
    fields.update(
        sensor="TMF8829", source="desktop_gui_zeromq", mode=mode, focal_plane_mode=fp_mode,
        serial_number=np.uint32(serial), result_layout=layout,
        raw_bin_width_ps=raw_bin_width, bin_width_ps=raw_bin_width * factor,
        bin_width_mm=raw_bin_width * factor * LIGHT_SPEED_MM_PER_PS / 2, bin_merge_factor=factor,
        zero_bin=np.nan if args.zero_bin is None else args.zero_bin,
    )
    filename = args.output or Path(f"tmf8829_gui_{mode}.npz")
    return write_npz(daily_output_dir() / filename.name, fields)


def view_live(args):
    import matplotlib.pyplot as plt

    row, col = args.zone
    figure, axes = plt.subplots(figsize=(10, 5), layout="constrained")
    line, = axes.plot([], [], color="tab:blue", linewidth=1.3)
    peak, = axes.plot([], [], "ro", markersize=5)
    axes.set(xlabel="Bin index", ylabel="Counts", title="Waiting for a live TMF8829 histogram...")
    axes.grid(alpha=0.35)
    plt.show(block=False)

    reason = "Check the ZeroMQ server, Histograms tab and Run in the desktop GUI."
    last_frame_time = time.monotonic()
    waiting = False
    try:
        with subscribe(args.driver_dir, latest_only=True) as subscriber:
            while plt.fignum_exists(figure.number):
                figure.canvas.flush_events()
                if not plt.fignum_exists(figure.number):
                    break
                if subscriber.poll(50, zmq.POLLIN):
                    try:
                        frame, settings = decode_packet(subscriber.recv())
                    except (ValueError, IndexError) as error:
                        reason = str(error)
                    else:
                        histogram_grid = frame["voxel"]
                        if row >= histogram_grid.shape[0] or col >= histogram_grid.shape[1]:
                            raise ValueError(f"Zone [{row}, {col}] is outside the {settings[2]} grid.")
                        histogram = histogram_grid[row, col]
                        distances = frame["distance_mm"][row, col]
                        peaks = ", ".join(f"P{i + 1} {distance:.2f} mm"
                                          for i, distance in enumerate(distances) if np.isfinite(distance))
                        subtitle = peaks or "No valid firmware range"
                        line.set_data(np.arange(histogram.size), histogram)
                        axes.set_xlim(-0.5, histogram.size - 0.5)
                        axes.set_ylim(0, max(1, histogram.max() * 1.1))
                        if np.any(histogram):
                            index = int(np.argmax(histogram))
                            peak.set_data([index], [histogram[index]])
                            bin_width_mm = np.nan
                            zero_bin = np.nan
                            if args.zero_bin is not None:
                                raw_grid = frame.get("voxel_raw", histogram_grid)
                                factor = raw_grid.shape[-1] // histogram.size
                                bin_width_mm = args.bin_width_ps * factor * LIGHT_SPEED_MM_PER_PS / 2
                                zero_bin = args.zero_bin
                            subtitle += "\nMax bin: " + describe_histogram_bin(
                                index, histogram[index], bin_width_mm, zero_bin)
                        else:
                            peak.set_data([], [])
                        axes.set_title(f"TMF8829 live - {settings[2]} - zone [{row}, {col}]"
                                       f" - frame #{frame['result_frame_number']}\n{subtitle}")
                        figure.canvas.draw_idle()
                        last_frame_time = time.monotonic()
                        waiting = False
                        reason = "Waiting for the next complete histogram."
                if not waiting and time.monotonic() - last_frame_time >= args.timeout:
                    axes.set_title(f"No recent TMF8829 histogram\n{reason}")
                    figure.canvas.draw_idle()
                    waiting = True
    finally:
        plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver-dir", type=Path, default=DEFAULT_DRIVER, help="Official Python driver repository")
    parser.add_argument("--frames", type=int, help="Number of complete measurements to save (default: 1)")
    parser.add_argument("--live", action="store_true", help="Show the latest histogram in a live window")
    parser.add_argument("--zone", nargs=2, type=int, metavar=("ROW", "COL"), help="Zone for live view (default: 3 3)")
    parser.add_argument("--timeout", type=float, default=15.0, help="Seconds to wait for each complete measurement")
    parser.add_argument("--output", type=Path, help="NPZ filename in today's output directory")
    parser.add_argument("--bin-width-ps", type=float, help="Known raw histogram bin width in picoseconds")
    parser.add_argument("--zero-bin", type=float, help="Calibrated zero bin in the saved histogram")
    args = parser.parse_args()
    if args.live and (args.frames is not None or args.output is not None):
        parser.error("Use --frames and --output for recording, or --live for viewing")
    if args.zone is not None and (not args.live or min(args.zone) < 0):
        parser.error("--zone requires --live and nonnegative row and column indices")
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
            print(f"Saved {record(args)}", flush=True)
    except KeyboardInterrupt:
        print("Live view stopped." if args.live else "Recording cancelled before saving.", file=sys.stderr)
        return 130
    except (OSError, ImportError, ValueError, zmq.ZMQError) as error:
        print(f"TMF8829 GUI capture: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
