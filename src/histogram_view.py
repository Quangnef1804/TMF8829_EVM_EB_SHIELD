"""Display saved TMF8829 histograms, playback, and spatial feature maps."""

import numpy as np

from .capture_io import load_zone_histogram
from .histogram_analysis import (
    ComparisonAxis,
    HistogramTrace,
    DEFAULT_MAX_PEAKS,
    DEFAULT_MIN_PROMINENCE,
    DEFAULT_MIN_SNR,
    closest_peak_gap,
    extract_histogram_features,
    measure_fwhm,
)


def read_zone_histograms(path, zone, zero_bin, raw):
    print(f"Reading {path}...", flush=True)
    data = load_zone_histogram(path, zone, raw=raw, include_firmware=True)
    print(f"  Histogram grid {data.grid_shape}", flush=True)
    origin = data.zero_bin if zero_bin is None else zero_bin
    return data.counts, data.firmware_mm, data.bin_width_mm, origin, data.bin_width_ps


def inspect_npz(path, *, frame=-1, zone=(3, 3), zero_bin=None, no_plot=False, raw=False, play_fps=None,
                max_peaks=DEFAULT_MAX_PEAKS, min_snr=DEFAULT_MIN_SNR, min_prominence=DEFAULT_MIN_PROMINENCE):
    histograms, distances, bin_width_mm, zero_bin, width_ps = read_zone_histograms(path, zone, zero_bin, raw)
    if not -len(histograms) <= frame < len(histograms):
        raise ValueError(f"Frame {frame} is out of range for {len(histograms)} saved frames.")
    has_distance_width = np.isfinite(bin_width_mm) and bin_width_mm > 0
    bin_width_ps = width_ps if np.isfinite(width_ps) and width_ps > 0 else None
    if np.isfinite(zero_bin) and bin_width_ps is None and not has_distance_width:
        raise ValueError("A known bin width is required to use the supplied zero bin.")
    if bin_width_ps is not None:
        print(f"  Histogram bin width: {bin_width_ps:g} ps/bin", flush=True)
    if play_fps is not None:
        playback_peaks(histograms, distances, zone, bin_width_mm, zero_bin, frame % len(histograms), play_fps,
                       bin_width_ps=bin_width_ps, max_peaks=max_peaks, min_snr=min_snr, min_prominence=min_prominence)
        return

    histogram = histograms[frame]
    ranges = firmware_range_label(distances[frame])
    print(f"Histogram for zone [{zone[0]}, {zone[1]}] ({histogram.size} bins)", flush=True)
    print(histogram.tolist())
    print(ranges)
    if np.any(histogram):
        peak_bin = int(np.argmax(histogram))
        peak = describe_histogram_bin(peak_bin, histogram[peak_bin], bin_width_mm, zero_bin,
                                      bin_width_ps=bin_width_ps)
        print(f"Peak: {peak}")
    if not no_plot:
        plot_histogram(histogram, zone, ranges, bin_width_mm, zero_bin, bin_width_ps=bin_width_ps)


def describe_histogram_bin(bin_index, count, bin_width_mm, zero_bin, *, bin_width_ps=None):
    description = f"Bin {bin_index} | {count:,} counts"
    if bin_width_ps is not None:
        calibrated = np.isfinite(zero_bin)
        origin = zero_bin if calibrated else 0.0
        label = "ToF" if calibrated else "axis time"
        description += f" | {label} {(bin_index - origin) * bin_width_ps:.3f} ps"
    if np.isfinite(zero_bin) and np.isfinite(bin_width_mm) and bin_width_mm > 0:
        distance_mm = (bin_index - zero_bin) * bin_width_mm
        description += f" | {distance_mm:.2f} mm"
    return description


def firmware_range_label(distances):
    peaks = [f"peak {index + 1} = {distance:.2f} mm"
             for index, distance in enumerate(distances) if np.isfinite(distance)]
    return "Firmware range: " + (", ".join(peaks) if peaks else "no valid return")


def histogram_view(ax, bin_count, zone, bin_width_mm, zero_bin, *, bin_width_ps=None, multi_peak=False):
    bins = np.arange(bin_count)
    line, = ax.plot(bins, np.zeros(bin_count), color="tab:blue", linewidth=1.3)
    peak_line = ax.axvline(0, color="tab:red", linestyle="--", alpha=0.65, visible=False)
    peak_dot, = ax.plot([], [], "o", color="tab:red", zorder=3, visible=False)
    peak_note = ax.annotate("", xy=(0, 0), xytext=(14, -12), textcoords="offset points", va="top",
                            bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="tab:red"),
                            visible=False)
    empty_note = ax.text(0.5, 0.85, "All bins are zero", transform=ax.transAxes, ha="center", visible=False)
    if multi_peak:
        peak_guides, = ax.plot([], [], "--", color="tab:red", alpha=0.65)
    ax.set(xlabel="Bin index", ylabel="Counts", xlim=(-0.5, bin_count - 0.5))
    ax.minorticks_on()
    ax.set_xticks(bins[::max(1, bin_count // 16)])
    ax.grid(which="major", color="0.78", linewidth=0.8)
    ax.grid(which="minor", color="0.91", linewidth=0.5)

    if bin_width_ps is not None and np.isfinite(bin_width_ps):
        calibrated = np.isfinite(zero_bin)
        origin = zero_bin if calibrated else 0.0
        time_axis = ax.secondary_xaxis("top", functions=(
            lambda index: (index - origin) * bin_width_ps,
            lambda time: time / bin_width_ps + origin,
        ))
        time_axis.set_xlabel("Calibrated time of flight (ps)" if calibrated else "Time on histogram axis (ps)")
    elif np.isfinite(zero_bin):
        distance_axis = ax.secondary_xaxis("top", functions=(
            lambda index: (index - zero_bin) * bin_width_mm,
            lambda distance: distance / bin_width_mm + zero_bin,
        ))
        distance_axis.set_xlabel("Estimated distance from the supplied zero bin (mm)")

    def bin_label(index, count):
        return describe_histogram_bin(index, count, bin_width_mm, zero_bin, bin_width_ps=bin_width_ps)

    def format_coord(x, _y):
        index = int(round(x))
        if 0 <= index < bin_count:
            return bin_label(index, line.get_ydata()[index])
        return ""

    def update(histogram, firmware_ranges, frame_label="", peak_position=None):
        line.set_ydata(histogram)
        ax.set_title(f"TMF8829 histogram - zone [{zone[0]}, {zone[1]}]{frame_label}\n{firmware_ranges}")
        strongest = int(np.argmax(histogram))
        if multi_peak:
            positions = np.sort(peak_position[np.isfinite(peak_position)]).astype(int)
            counts = histogram[positions]
            peak_dot.set_data(positions, counts)
            peak_dot.set_visible(positions.size > 0)
            guides = np.column_stack((positions, positions, np.full(positions.size, np.nan)))
            heights = np.column_stack((np.zeros(positions.size), counts, np.full(positions.size, np.nan)))
            peak_guides.set_data(guides.ravel(), heights.ravel())
            empty_note.set_visible(positions.size == 0)
            empty_note.set_text("All bins are zero" if histogram[strongest] == 0 else "No peak passed the selection")
            return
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
            labels = bin_label(peak_bin, count).split(" | ")
            if bin_width_ps is not None and np.isfinite(bin_width_ps):
                if not np.isfinite(zero_bin):
                    labels.pop()
                axis_time = f"{peak_bin * bin_width_ps:,.3f}".rstrip("0").rstrip(".")
                labels.insert(2, f"Bin-axis time: {axis_time} ps")
            else:
                labels.insert(2, "Bin-axis time: n/a")
            baseline = float(np.median(histogram))
            fwhm = (measure_fwhm(histogram, peak_bin, (float(count) + baseline) / 2, 0, bin_count - 1)
                    if count > baseline else np.nan)
            labels.append(f"FWHM: {fwhm:.3f} bin" if np.isfinite(fwhm) else "FWHM: n/a")
            peak_note.set_text("\n".join(["Peak", *labels]))
            return peak_bin
        return None

    ax.format_coord = format_coord
    return update


def plot_histogram(histogram, zone, firmware_ranges, bin_width_mm, zero_bin, *, bin_width_ps=None):
    import matplotlib.pyplot as plt
    from matplotlib.transforms import offset_copy

    figure, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    update = histogram_view(ax, histogram.size, zone, bin_width_mm, zero_bin, bin_width_ps=bin_width_ps)
    ax.set_ylim(0, max(1, float(histogram.max()) * 1.08))
    peak_bin = update(histogram, firmware_ranges)
    if peak_bin and bin_width_ps is not None and np.isfinite(bin_width_ps) and bin_width_ps > 0:
        under_axis = offset_copy(ax.get_xaxis_transform(), fig=figure, y=-36, units="points")
        ax.annotate("", xy=(peak_bin, 0), xytext=(0, 0), xycoords=under_axis, annotation_clip=False,
                    arrowprops=dict(arrowstyle="<->", color="tab:red", linewidth=1.1, shrinkA=0, shrinkB=0))
        duration = f"{peak_bin * bin_width_ps:,.3f}".rstrip("0").rstrip(".")
        ax.annotate(f"Bin 0 to bin {peak_bin}  ·  {duration} ps", xy=(0, 0), xycoords=under_axis,
                    xytext=(0, -7), textcoords="offset points", annotation_clip=False,
                    va="top", color="tab:red", fontsize=9)
    plt.show()


def play_histograms(histograms, distances, zone, bin_width_mm, zero_bin, start_frame, fps, *,
                    details=None, trend=None, title=None, bin_width_ps=None, peak_positions=None):
    import matplotlib.pyplot as plt
    from matplotlib.widgets import Button, Slider

    last_frame = len(histograms) - 1
    if last_frame == 0 and details is None:
        print("This capture contains one frame. Opening its histogram.", flush=True)
        plot_histogram(histograms[0], zone, firmware_range_label(distances[0]), bin_width_mm, zero_bin,
                       bin_width_ps=bin_width_ps)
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
    update = histogram_view(ax, histograms.shape[-1], zone, bin_width_mm, zero_bin, bin_width_ps=bin_width_ps,
                            multi_peak=np.ndim(peak_positions) == 2)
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


def playback_peaks(histograms, distances, zone, bin_width_mm, zero_bin, start_frame, fps, *,
                   bin_width_ps, max_peaks, min_snr, min_prominence):
    features = extract_histogram_features(histograms[:, None, None, :], max_peaks=max_peaks,
                                          min_snr=min_snr, min_prominence=min_prominence)
    positions = features["peak_position_map"][:, 0, 0]
    counts = features["peak_count_map"][:, 0, 0]
    gaps = closest_peak_gap(positions)

    def details(index):
        selected = np.sort(positions[index, np.isfinite(positions[index])]).astype(int)
        width_text = f"{bin_width_ps:g} ps/bin" if bin_width_ps is not None else "Bin width unavailable"
        lines = [f"Frame {index}  |  {width_text}", f"Detected peaks  {counts[index]} ({len(selected)} shown)", ""]
        for position in selected:
            lines.append(f"Bin {position:>3}  {histograms[index, position]:>8,} counts")
        if np.isfinite(gaps[index]):
            separation = f"{gaps[index]:g} bins"
            if bin_width_ps is not None:
                separation += f" / {gaps[index] * bin_width_ps:.3f} ps"
            lines.extend(("", f"Closest pair  {separation}"))
        return "\n".join(lines)

    trend = ("Gap (bins)", gaps) if bin_width_ps is None else ("Gap (ps)", gaps * bin_width_ps)
    play_histograms(histograms, distances, zone, bin_width_mm, zero_bin, start_frame, fps,
                    details=details, trend=trend, bin_width_ps=bin_width_ps,
                    peak_positions=positions, title="TMF8829 histogram sequence")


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


def plot_series_maps(maps, summary):
    import matplotlib.pyplot as plt

    gaps_ps = summary["median_gap_ps"]
    has_width = np.isfinite(maps["bin_width_ps"]) and maps["bin_width_ps"] > 0
    plots = (
        (maps["firmware_distance_map"][0, ..., 0], "First frame distance", "mm", None),
        (summary["distance_median_mm"][..., 0], "Median distance", "mm", None),
        (summary["distance_sd_mm"][..., 0], "Distance standard deviation", "mm", None),
        (summary["distance_valid_rate"][..., 0] * 100, "Valid distance frames", "%", 100),
        (summary["multi_peak_rate"] * 100, "Frames with multiple peaks", "%", 100),
        (gaps_ps if has_width else summary["median_gap_bins"], "Median closest peak gap",
         "ps" if has_width else "bins", None),
    )
    figure, panels = plt.subplots(2, 3, figsize=(13, 7), layout="constrained")
    figure.suptitle(f"TMF8829 {maps['mode']} - {len(maps['frame_indices'])} frames | firmware slot 1")
    colors = plt.get_cmap("viridis").with_extremes(bad="#e5e7eb")
    for ax, (grid, title, unit, limit) in zip(panels.flat, plots):
        image = ax.imshow(np.ma.masked_invalid(grid), cmap=colors, interpolation="nearest",
                          vmin=0 if limit is not None else None, vmax=limit)
        ax.set(title=title, xlabel="Column", ylabel="Row")
        figure.colorbar(image, ax=ax, label=unit, shrink=0.82)
    plt.show()


def plot_histogram_comparison(traces: list[HistogramTrace], axis: ComparisonAxis, *, normalize: bool = False):
    """Overlay each trace on its own coordinates and summarize its strongest peak."""
    import matplotlib.pyplot as plt

    figure, (plot, metrics) = plt.subplots(
        1, 2, figsize=(13, max(5, 1.05 * len(traces))), width_ratios=(3, 1.35), layout="constrained",
    )
    figure.suptitle("TMF8829 histogram comparison")
    plot.set(xlabel=axis.label, ylabel="Counts / trace maximum" if normalize else "Counts per bin")
    plot.minorticks_on()
    plot.grid(which="major", color="0.80", linewidth=0.8)
    plot.grid(which="minor", color="0.92", linewidth=0.5)
    metrics.set_axis_off()
    metrics.set_title("Strongest retained peak", loc="left")

    for index, (trace, x) in enumerate(zip(traces, axis.coordinates)):
        peak_count = float(trace.counts.max())
        y = trace.counts / peak_count if normalize and peak_count > 0 else trace.counts
        row, col = trace.zone
        line, = plot.plot(x, y, linewidth=1.6, label=f"{trace.label} · {trace.mode} [{row}, {col}]")
        peaks = trace.peak_bins
        if peaks.size:
            plot.scatter(x[peaks], y[peaks], color=line.get_color(), s=23, zorder=3)
            summary = f"Bin {peaks[0]}"
            if axis.unit != "bin":
                summary += f" · {x[peaks[0]]:.3f} {axis.unit}"
            width = trace.peak_fwhm[0]
            fwhm = f"{width:.2f} bins" if np.isfinite(width) else "n/a"
            if axis.unit != "bin" and np.isfinite(width):
                fwhm += f" ({width * axis.bin_width(trace):.3f} {axis.unit})"
            summary += (f"\nAmplitude {trace.peak_amplitude[0]:.2f} counts above background"
                        f"\nSNR {trace.peak_snr[0]:.2f} · FWHM {fwhm}")
        else:
            summary = "No peak passed the selection"
        top = 1 - index / len(traces)
        metrics.text(0, top, f"{trace.label} · {trace.frame_label}", transform=metrics.transAxes,
                     va="top", fontweight="bold", color=line.get_color(), wrap=True)
        metrics.annotate(summary, xy=(0, top), xycoords="axes fraction", xytext=(0, -15),
                         textcoords="offset points", va="top", fontsize=9)

    plot.set_ylim(bottom=0)
    plot.legend(loc="best")
    plt.show()
