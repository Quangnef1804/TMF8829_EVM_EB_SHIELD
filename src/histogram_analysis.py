"""Inspect a saved TMF8829 histogram or extract feature maps across its full grid."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "outputs"
JST = timezone(timedelta(hours=9), name="JST")


def daily_output_dir():
    return OUTPUT_ROOT / datetime.now(JST).strftime("%Y%m%d")


def resolve_input(path):
    path = path.expanduser()
    if path.is_file() or path.parent != Path("."):
        return path
    return daily_output_dir() / path.name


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


def describe_histogram_bin(bin_index, count, bin_width_mm, zero_bin):
    description = f"Bin {bin_index} | {count:,} counts"
    if np.isfinite(zero_bin):
        distance_mm = (bin_index - zero_bin) * bin_width_mm
        description += f" | {distance_mm:.2f} mm"
    return description


def histogram_view(ax, bin_count, zone, bin_width_mm, zero_bin, *, time_bin_ns=None):
    bins = np.arange(bin_count)
    line, = ax.plot(bins, np.zeros(bin_count), color="tab:blue", linewidth=1.3)
    peak_line = ax.axvline(0, color="tab:red", linestyle="--", alpha=0.65, visible=False)
    peak_dot, = ax.plot([], [], "o", color="tab:red", zorder=3, visible=False)
    peak_note = ax.annotate("", xy=(0, 0), xytext=(14, -12), textcoords="offset points", va="top",
                            bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="tab:red"),
                            visible=False)
    empty_note = ax.text(0.5, 0.85, "All bins are zero", transform=ax.transAxes, ha="center", visible=False)
    ax.set(xlabel="Bin index", ylabel="Counts", xlim=(-0.5, bin_count - 0.5))
    ax.minorticks_on()
    ax.set_xticks(bins[::max(1, bin_count // 16)])
    ax.grid(which="major", color="0.78", linewidth=0.8)
    ax.grid(which="minor", color="0.91", linewidth=0.5)

    if time_bin_ns is not None and np.isfinite(time_bin_ns):
        calibrated = np.isfinite(zero_bin)
        origin = zero_bin if calibrated else 0.0
        time_axis = ax.secondary_xaxis("top", functions=(
            lambda index: (index - origin) * time_bin_ns,
            lambda time: time / time_bin_ns + origin,
        ))
        time_axis.set_xlabel("Calibrated time of flight (ns)" if calibrated else "Time on histogram axis (ns)")
    elif np.isfinite(zero_bin):
        distance_axis = ax.secondary_xaxis("top", functions=(
            lambda index: (index - zero_bin) * bin_width_mm,
            lambda distance: distance / bin_width_mm + zero_bin,
        ))
        distance_axis.set_xlabel("Estimated distance from the supplied zero bin (mm)")

    def bin_label(index, count):
        if time_bin_ns is None:
            return describe_histogram_bin(index, count, bin_width_mm, zero_bin)
        return describe_histogram_bin(index, count, bin_width_mm, np.nan)

    def format_coord(x, _y):
        index = int(round(x))
        if 0 <= index < bin_count:
            return bin_label(index, line.get_ydata()[index])
        return ""

    def update(histogram, firmware_ranges, frame_label="", peak_position=None):
        line.set_ydata(histogram)
        ax.set_title(f"TMF8829 histogram - zone [{zone[0]}, {zone[1]}]{frame_label}\n{firmware_ranges}")
        strongest = int(np.argmax(histogram))
        position = strongest if peak_position is None else peak_position
        peak_bin = int(round(position)) if np.isfinite(position) else strongest
        count = histogram[peak_bin]
        has_peak = np.isfinite(position) and count > 0
        peak_line.set_visible(has_peak)
        peak_dot.set_visible(has_peak)
        peak_note.set_visible(has_peak)
        empty_note.set_visible(not has_peak)
        empty_note.set_text("All bins are zero" if histogram[strongest] == 0 else "No peak passed the selection")
        if has_peak:
            peak_line.set_xdata([peak_bin, peak_bin])
            peak_dot.set_data([peak_bin], [count])
            peak_note.xy = (peak_bin, count)
            on_left = peak_bin < bin_count / 2
            below_peak = count > 0.6 * ax.get_ylim()[1]
            peak_note.set_position((14 if on_left else -14, -12 if below_peak else 12))
            peak_note.set_ha("left" if on_left else "right")
            peak_note.set_va("top" if below_peak else "bottom")
            label = bin_label(peak_bin, count).replace(" | ", "\n")
            peak_note.set_text("Peak\n" + label)

    ax.format_coord = format_coord
    return update


def firmware_range_label(distances):
    peaks = [f"peak {index + 1} = {distance:.2f} mm"
             for index, distance in enumerate(distances) if np.isfinite(distance)]
    return "Firmware range: " + (", ".join(peaks) if peaks else "no valid return")


def plot_histogram(histogram, zone, firmware_ranges, bin_width_mm, zero_bin):
    import matplotlib.pyplot as plt

    _, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    update = histogram_view(ax, histogram.size, zone, bin_width_mm, zero_bin)
    ax.set_ylim(0, max(1, float(histogram.max()) * 1.08))
    update(histogram, firmware_ranges)
    plt.show()


def play_histograms(histograms, distances, zone, bin_width_mm, zero_bin, start_frame, fps, *,
                    details=None, trend=None, title=None, time_bin_ns=None, peak_positions=None):
    import matplotlib.pyplot as plt
    from matplotlib.widgets import Button, Slider

    last_frame = len(histograms) - 1
    if last_frame == 0 and details is None:
        print("This capture contains one frame. Opening its histogram.", flush=True)
        plot_histogram(histograms[0], zone, firmware_range_label(distances[0]), bin_width_mm, zero_bin)
        return

    if details is None:
        figure, ax = plt.subplots(figsize=(10, 6))
        figure.subplots_adjust(left=0.1, right=0.96, bottom=0.25, top=0.79)
    else:
        figure = plt.figure(figsize=(13, 7))
        figure.suptitle(title)
        grid = figure.add_gridspec(2, 2, width_ratios=(1.7, 1), height_ratios=(3, 1),
                                   left=0.08, right=0.97, bottom=0.23, top=0.79, hspace=0.55, wspace=0.26)
        ax = figure.add_subplot(grid[0, 0])
        trend_ax = figure.add_subplot(grid[1, 0])
        info_ax = figure.add_subplot(grid[:, 1])
        info_ax.set_axis_off()
        info = info_ax.text(0, 1, "", va="top", fontfamily="monospace", fontsize=9)
        label, values = trend
        trend_ax.plot(np.arange(len(values)), values, color="tab:blue", marker=".", markersize=3)
        trend_ax.set(xlabel="Frame index", ylabel=label, xlim=(-0.5, last_frame + 0.5))
        trend_ax.grid(alpha=0.3)
        if not np.isfinite(values).any():
            trend_ax.text(0.5, 0.5, "No data for this metric", transform=trend_ax.transAxes, ha="center")
        playhead = trend_ax.axvline(start_frame, color="tab:red", linewidth=1)
    update = histogram_view(ax, histograms.shape[-1], zone, bin_width_mm, zero_bin, time_bin_ns=time_bin_ns)
    ax.set_ylim(0, max(1, float(histograms.max()) * 1.08))

    def render(index):
        selected = None if peak_positions is None else peak_positions[index]
        update(histograms[index], firmware_range_label(distances[index]), f" - frame {index}/{last_frame}", selected)
        if details is not None:
            info.set_text(details(index))
            playhead.set_xdata([index, index])
        figure.canvas.draw_idle()

    if last_frame == 0:
        render(0)
        plt.show(block=True)
        return

    button = Button(figure.add_axes([0.10, 0.065, 0.13, 0.065]), "Play")
    slider = Slider(figure.add_axes([0.34, 0.084, 0.54, 0.028]), "Frame", 0, last_frame,
                    valinit=start_frame, valstep=1, valfmt="%d")
    interval = max(1, round(min(1000 / fps, 2**31 - 1)))
    timer = figure.canvas.new_timer(interval=interval)
    playing = False

    def set_playing(enabled):
        nonlocal playing
        playing = enabled
        button.label.set_text("Pause" if enabled else "Play")
        if enabled:
            timer.start()
        else:
            timer.stop()
        figure.canvas.draw_idle()

    def show_frame(value):
        index = int(value)
        render(index)
        if playing and index == last_frame:
            set_playing(False)

    def advance():
        slider.set_val(min(int(slider.val) + 1, last_frame))

    def toggle(_event):
        if playing:
            set_playing(False)
        else:
            if int(slider.val) == last_frame:
                slider.set_val(0)
            set_playing(True)

    slider.on_changed(show_frame)
    button.on_clicked(toggle)
    timer.add_callback(advance)
    show_frame(start_frame)
    if start_frame < last_frame:
        set_playing(True)
    try:
        plt.show(block=True)
    finally:
        timer.stop()


def select_histograms(data, raw):
    if "sensor" not in data or data["sensor"].item() != "TMF8829":
        raise ValueError("Select a TMF8829 capture NPZ.")

    stored = data["voxel"]
    if raw and "voxel_raw" in data:
        return data["voxel_raw"], "voxel_raw", stored.shape[-1]
    if raw and "bin_merge_factor" in data and int(data["bin_merge_factor"]) > 1:
        raise ValueError("The file uses merged bins and does not contain the original histogram.")
    return stored, "voxel", stored.shape[-1]


def read_zone_histograms(path, zone, zero_bin, raw):
    print(f"Reading {path}...", flush=True)
    row, col = zone
    with np.load(path, allow_pickle=False) as data:
        voxel, histogram_key, stored_bins = select_histograms(data, raw)
        if voxel.ndim != 4 or any(size == 0 for size in voxel.shape):
            raise ValueError("Expected a nonempty histogram grid (frames, rows, columns, bins).")
        distance = data["distance_mm"]
        if distance.ndim != 4 or distance.shape[:3] != voxel.shape[:3]:
            raise ValueError("Firmware distances must match the histogram grid.")
        print(f"  Histogram grid {voxel.shape}, reference {data['calib'].shape}", flush=True)
        if not (0 <= row < voxel.shape[1] and 0 <= col < voxel.shape[2]):
            raise ValueError(f"Zone [{row}, {col}] is outside the saved grid.")
        histograms = voxel[:, row, col].copy()
        distances = distance[:, row, col].copy()

        use_raw = histogram_key == "voxel_raw"
        bin_width_mm = float(data["bin_width_mm"])
        if use_raw:
            bin_width_mm *= stored_bins / voxel.shape[-1]
        if zero_bin is None:
            zero_bin = np.nan if use_raw else float(data["zero_bin"])
        if np.isfinite(zero_bin) and not (np.isfinite(bin_width_mm) and bin_width_mm > 0):
            raise ValueError("A calibrated bin width is required to show the distance axis.")
    return histograms, distances, bin_width_mm, zero_bin


def inspect_npz(path, *, frame=-1, zone=(3, 3), zero_bin=None, no_plot=False, raw=False, play_fps=None):
    histograms, distances, bin_width_mm, zero_bin = read_zone_histograms(path, zone, zero_bin, raw)
    if not -len(histograms) <= frame < len(histograms):
        raise ValueError(f"Frame {frame} is out of range for {len(histograms)} saved frames.")
    if play_fps is not None:
        play_histograms(histograms, distances, zone, bin_width_mm, zero_bin, frame % len(histograms), play_fps)
        return

    histogram = histograms[frame]
    ranges = firmware_range_label(distances[frame])
    print(f"Histogram for zone [{zone[0]}, {zone[1]}] ({histogram.size} bins)", flush=True)
    print(histogram.tolist())
    print(ranges)
    if np.any(histogram):
        peak_bin = int(np.argmax(histogram))
        print("Peak: " + describe_histogram_bin(peak_bin, histogram[peak_bin], bin_width_mm, zero_bin))
    if not no_plot:
        plot_histogram(histogram, zone, ranges, bin_width_mm, zero_bin)


def measure_fwhm(histogram, position, height, left_bound, right_bound):
    left = np.flatnonzero(histogram[left_bound:position] <= height)
    right = np.flatnonzero(histogram[position + 1:right_bound + 1] <= height)
    if left.size == 0 or right.size == 0:
        return np.nan

    left_bin = left_bound + left[-1]
    right_bin = position + 1 + right[0]
    left_crossing = left_bin + (height - histogram[left_bin]) / (histogram[left_bin + 1] - histogram[left_bin])
    right_crossing = right_bin - (height - histogram[right_bin]) / (histogram[right_bin - 1] - histogram[right_bin])
    return right_crossing - left_crossing


def extract_histogram_features(voxel, *, max_peaks, min_snr, min_prominence, peak_window=None):
    from scipy.signal import find_peaks

    if voxel.ndim != 4 or any(size == 0 for size in voxel.shape) or voxel.shape[-1] < 3:
        raise ValueError("Histograms must have shape (frames, rows, columns, bins), with at least three bins.")
    if not np.issubdtype(voxel.dtype, np.number) or np.iscomplexobj(voxel):
        raise ValueError("Histogram counts must be real numbers.")

    if peak_window is not None and not 0 <= peak_window[0] < peak_window[1] <= voxel.shape[-1]:
        raise ValueError("peak_window must be [start, stop) within the histogram bins.")

    grid_shape = voxel.shape[:-1]
    peak_shape = (*grid_shape, max_peaks)
    positions = np.full(peak_shape, np.nan, dtype=np.float32)
    amplitudes = np.full_like(positions, np.nan)
    snr = np.full_like(positions, np.nan)
    fwhm = np.full_like(positions, np.nan)
    background = np.empty(grid_shape, dtype=np.float32)
    peak_count = np.zeros(grid_shape, dtype=np.uint32)

    for frame_index, frame in enumerate(voxel):
        if not np.isfinite(frame).all() or np.any(frame < 0):
            raise ValueError("Histogram counts must be finite and nonnegative.")
        baselines = np.median(frame, axis=-1)
        background[frame_index] = baselines
        for row, col in np.ndindex(baselines.shape):
            histogram = frame[row, col]
            baseline = baselines[row, col]
            noise = np.sqrt(max(baseline, 1.0))
            peaks, _ = find_peaks(histogram, height=baseline + min_snr * noise, prominence=min_prominence)
            zone = (frame_index, row, col)
            strengths = histogram[peaks] - baseline
            candidates = np.arange(peaks.size)
            if peak_window is not None:
                candidates = candidates[(peaks >= peak_window[0]) & (peaks < peak_window[1])]
            peak_count[zone] = candidates.size
            peak_order = candidates[np.argsort(-strengths[candidates], kind="stable")[:max_peaks]]
            for layer, peak_index in enumerate(peak_order):
                position = peaks[peak_index]
                amplitude = strengths[peak_index]
                left_bound = peaks[peak_index - 1] if peak_index > 0 else 0
                right_bound = peaks[peak_index + 1] if peak_index + 1 < peaks.size else histogram.size - 1
                target = (*zone, layer)
                positions[target] = position
                amplitudes[target] = amplitude
                snr[target] = amplitude / noise
                fwhm[target] = measure_fwhm(histogram, position, baseline + amplitude / 2, left_bound, right_bound)

    return {
        "peak_position_map": positions,
        "peak_amplitude_map": amplitudes,
        "snr_map": snr,
        "fwhm_map": fwhm,
        "background_map": background,
        "peak_count_map": peak_count,
    }


def build_feature_maps(path, *, frame, raw, max_peaks, min_snr, min_prominence):
    with np.load(path, allow_pickle=False) as data:
        voxel, histogram_key, _ = select_histograms(data, raw)
        if voxel.ndim != 4 or len(voxel) == 0:
            raise ValueError("The capture must have a nonempty (frames, rows, columns, bins) histogram array.")
        frame_indices = np.arange(len(voxel))
        if frame is not None:
            if not -len(voxel) <= frame < len(voxel):
                raise ValueError(f"Frame {frame} is out of range for {len(voxel)} saved frames.")
            frame_indices = frame_indices[[frame]]

        distances = data["distance_mm"]
        confidence_codes = data["snr_raw"]
        if (distances.ndim != 4 or distances.shape[:-1] != voxel.shape[:-1] or distances.shape[-1] == 0
                or confidence_codes.shape != distances.shape):
            raise ValueError("Firmware arrays must match the histogram grid and contain a peak axis.")

        print(f"Analyzing {len(frame_indices)} frame(s), {voxel.shape[1]} rows x {voxel.shape[2]} columns, "
              f"{voxel.shape[-1]} bins per zone...", flush=True)
        maps = extract_histogram_features(
            voxel if frame is None else voxel[frame_indices],
            max_peaks=max_peaks, min_snr=min_snr, min_prominence=min_prominence,
        )
        firmware_distances = distances[frame_indices].astype(np.float32, copy=False)
        codes = confidence_codes[frame_indices]
        confidence = np.full(codes.shape, np.nan, dtype=np.float32)
        valid_distances = np.isfinite(firmware_distances) & (firmware_distances > 0)
        valid_codes = valid_distances & np.isfinite(codes)
        reported_codes = codes[valid_codes]
        if np.any((reported_codes < 0) | (reported_codes > 255) | (reported_codes != np.floor(reported_codes))):
            raise ValueError("Firmware SNR codes must be unsigned 8-bit values or missing.")
        confidence[valid_codes] = reported_codes
        # ams OSRAM AN001096, section 4.6.4.2: logarithmic confidence decoding.
        nonlinear = valid_codes & (codes > 40)
        growth_rate = float(np.float32(1.053676))  # The reference decoder uses a float constant.
        confidence[nonlinear] = np.floor(40 * np.power(growth_rate, codes[nonlinear].astype(np.float64) - 40))
        firmware_distances[~valid_distances] = np.nan

        rows, cols = voxel.shape[1:3]
        maps.update(
            firmware_distance_map=firmware_distances,
            firmware_confidence_map=confidence,
            sensor="TMF8829",
            mode=f"{cols}x{rows}",
            source_npz=str(path.resolve()),
            source_histogram_key=histogram_key,
            histogram_bins=voxel.shape[-1],
            frame_indices=frame_indices,
            max_peaks=max_peaks,
            min_snr=min_snr,
            min_prominence=min_prominence,
        )
        for key in ("result_frame_number", "result_frame_numbers", "histogram_frame_numbers",
                    "received_unix_ns", "received_monotonic_ns", "decode_duration_ns"):
            if key in data and data[key].shape[:1] == voxel.shape[:1]:
                maps[key] = data[key][frame_indices]
        for key in ("period_ms", "iterations", "serial_number"):
            if key in data:
                maps[key] = data[key]
    return maps


def plot_feature_maps(maps):
    import matplotlib.pyplot as plt

    plots = (
        ("peak_position_map", "Peak position", "Bin"),
        ("peak_amplitude_map", "Peak amplitude above background", "Counts"),
        ("snr_map", "Histogram SNR estimate", "Ratio"),
        ("fwhm_map", "Peak width at half maximum", "Bins"),
        ("background_map", "Background", "Counts per bin"),
        ("peak_count_map", "Detected peaks", "Peaks per zone"),
        ("firmware_distance_map", "Firmware distance", "mm"),
        ("firmware_confidence_map", "Firmware confidence", "Decoded SNR"),
    )
    figure, panels = plt.subplots(2, 4, figsize=(16, 7), layout="constrained")
    figure.suptitle(f"TMF8829 {maps['mode']} - frame {maps['frame_indices'][-1]}")
    colors = plt.get_cmap("viridis").with_extremes(bad="#e5e7eb")
    for ax, (key, title, unit) in zip(panels.flat, plots):
        grid = maps[key][-1]
        if grid.ndim == 3:
            grid = grid[..., 0]
            title += " (peak 1)"
        image = ax.imshow(np.ma.masked_invalid(grid), cmap=colors, interpolation="nearest")
        ax.set(title=title, xlabel="Column", ylabel="Row")
        figure.colorbar(image, ax=ax, label=unit, shrink=0.82)
    plt.show()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.histogram_analysis import main

    raise SystemExit(main())
