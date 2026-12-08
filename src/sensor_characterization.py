"""Summarize TMF8829 feature captures with optional experimental ground truth."""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

if __package__:
    from .histogram_analysis import JST, OUTPUT_ROOT, resolve_input
else:
    from histogram_analysis import JST, OUTPUT_ROOT, resolve_input


FEATURE_COLUMNS = {
    "histogram_snr_median": "snr_map",
    "fwhm_median_bins": "fwhm_map",
    "amplitude_median_counts": "peak_amplitude_map",
    "background_median_counts": "background_map",
}


def load_runs(input_path, manifest):
    if manifest is None:
        path = resolve_input(input_path)
        return [(path, {}, path.parent)]

    manifest = manifest.expanduser().resolve()
    with manifest.open(encoding="utf-8-sig") as file:
        payload = json.load(file)
    entries = payload.get("captures") if isinstance(payload, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("The manifest needs a nonempty captures list.")

    runs = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("features"), str) or not entry["features"].strip():
            raise ValueError("Each capture in the manifest needs a features path.")
        path = (manifest.parent / Path(entry["features"]).expanduser()).resolve()
        runs.append((path, entry, manifest.parent))
    return runs


def optional_number(metadata, key, *, upper=None):
    value = metadata.get(key)
    if value is None:
        return None
    if (type(value) not in (int, float) or not np.isfinite(value) or value < 0
            or (upper is not None and value > upper)):
        bound = f" up to {upper}" if upper is not None else ""
        raise ValueError(f"{key} must be a finite nonnegative number{bound}.")
    return value


def selected_layer(array, index, key, grid_shape):
    if type(index) is not int or index < 0:
        raise ValueError(f"The layer for {key} must be a nonnegative integer.")
    if array.ndim != 4 or array.shape[:3] != grid_shape or index >= array.shape[-1]:
        raise ValueError(f"{key} has an incompatible shape or does not have layer {index}.")
    return array[..., index]


def zone_roi(bounds, rows, columns):
    if bounds is None:
        return np.ones((rows, columns), dtype=bool)
    if (not isinstance(bounds, list) or len(bounds) != 4 or any(type(v) is not int for v in bounds)
            or not (0 <= bounds[0] < bounds[1] <= rows and 0 <= bounds[2] < bounds[3] <= columns)):
        raise ValueError("roi must be [start_row, stop_row, start_column, stop_column] within the grid.")
    r0, r1, c0, c1 = bounds
    roi = np.zeros((rows, columns), dtype=bool)
    roi[r0:r1, c0:c1] = True
    return roi


def load_reference(specification, base, grid_shape, frame_indices):
    if specification is None:
        return None
    if isinstance(specification, str):
        path = (base / Path(specification).expanduser()).resolve()
        if path.suffix.lower() != ".npy":
            raise ValueError("Use a scalar distance in mm or a .npy file for ground_truth_mm.")
        values = np.load(path, allow_pickle=False)
        if not np.issubdtype(values.dtype, np.number) or np.iscomplexobj(values):
            raise ValueError("Ground-truth distances must be real numbers.")
        if values.shape == grid_shape[1:]:
            values = np.broadcast_to(values, grid_shape)
        elif (values.ndim == 3 and values.shape[1:] == grid_shape[1:]
                and frame_indices.max() < values.shape[0]):
            values = values[frame_indices]
        else:
            raise ValueError("Ground truth must match the zone grid and cover all original frame indices.")
    elif type(specification) in (int, float) and np.isfinite(specification) and specification > 0:
        values = np.broadcast_to(float(specification), grid_shape)
    else:
        raise ValueError("Scalar ground truth must be a positive finite distance in mm.")

    if np.isinf(values).any() or np.any(values <= 0):
        raise ValueError("Ground-truth arrays must contain positive finite distances or NaN.")
    return values


def median_or_none(values):
    finite = values[np.isfinite(values)]
    return float(np.median(finite)) if finite.size else None


def zone_means(values, mask):
    counts = np.count_nonzero(mask, axis=0)
    totals = np.sum(values, axis=0, where=mask, dtype=np.float64)
    means = np.full(counts.shape, np.nan)
    np.divide(totals, counts, out=means, where=counts > 0)
    return means, counts


def characterize(path, metadata, base, args, index):
    for key in ("id", "experiment", "material", "notes"):
        if metadata.get(key) is not None and not isinstance(metadata[key], str):
            raise ValueError(f"{key} must be text.")

    with np.load(path, allow_pickle=False) as data:
        if "sensor" not in data or data["sensor"].item() != "TMF8829":
            raise ValueError("Expected a TMF8829 feature-map NPZ.")
        distances = data["firmware_distance_map"]
        confidences = data["firmware_confidence_map"]
        if distances.ndim != 4 or any(size == 0 for size in distances.shape) or confidences.shape != distances.shape:
            raise ValueError("Firmware arrays must have matching (frames, rows, columns, peaks) shapes.")

        grid_shape = distances.shape[:3]
        frames, rows, columns = grid_shape
        frame_indices = data["frame_indices"]
        if (frame_indices.shape != (frames,) or not np.issubdtype(frame_indices.dtype, np.integer)
                or np.any(frame_indices < 0)):
            raise ValueError("frame_indices must contain the original nonnegative indices for all frames.")

        fw_index = metadata.get("firmware_peak", 0)
        hist_index = metadata.get("histogram_peak", 0)
        distance = selected_layer(distances, fw_index, "firmware_distance_map", grid_shape)
        confidence = confidences[..., fw_index]
        roi_2d = zone_roi(metadata.get("roi"), rows, columns)
        roi = np.broadcast_to(roi_2d, grid_shape)
        reference = load_reference(metadata.get("ground_truth_mm"), base, grid_shape, frame_indices)
        static_scene = metadata.get("static_scene", False)
        if type(static_scene) is not bool:
            raise ValueError("static_scene must be true or false.")

        valid_peaks = np.isfinite(distances) & (distances > 0)
        if args.min_confidence is not None:
            valid_peaks &= np.isfinite(confidences) & (confidences >= args.min_confidence)
        valid = roi & valid_peaks[..., fw_index]
        count = int(valid.sum())
        samples = int(roi_2d.sum()) * frames
        firmware_counts = np.count_nonzero(valid_peaks, axis=-1)
        peak_count = data["peak_count_map"]
        if peak_count.shape != grid_shape:
            raise ValueError("peak_count_map must match (frames, rows, columns).")
        histogram_multiple = peak_count[roi] > 1
        firmware_multiple = firmware_counts[roi] > 1

        record = {
            "capture_id": metadata.get("id", path.stem),
            "source_features": str(path.resolve()),
            "experiment": metadata.get("experiment"),
            "mode": f"{columns}x{rows}",
            "rows": rows,
            "columns": columns,
            "frames": frames,
            "roi_zones": int(roi_2d.sum()),
            "material": metadata.get("material"),
            "angle_deg": optional_number(metadata, "angle_deg", upper=90),
            "ambient_lux": optional_number(metadata, "ambient_lux"),
            "period_ms": optional_number(metadata, "period_ms"),
            "iterations_k": optional_number(metadata, "iterations_k"),
            "static_scene": static_scene,
            "histogram_peak": hist_index,
            "firmware_peak": fw_index,
            "firmware_peak_slots": distances.shape[-1],
            "histogram_bins": data["histogram_bins"].item() if "histogram_bins" in data else None,
            "source_histogram_key": data["source_histogram_key"].item() if "source_histogram_key" in data else None,
            "histogram_min_snr": data["min_snr"].item() if "min_snr" in data else None,
            "histogram_min_prominence": data["min_prominence"].item() if "min_prominence" in data else None,
            "min_confidence": args.min_confidence,
            "samples": samples,
            "valid_samples": count,
            "valid_rate": count / samples,
            "firmware_distance_median_mm": median_or_none(distance[valid]),
            "firmware_confidence_median": median_or_none(confidence[valid]),
            "histogram_peaks_mean": float(np.mean(peak_count[roi])),
            "histogram_multi_peak_rate": float(np.mean(histogram_multiple)),
            "firmware_multi_return_rate": float(np.mean(firmware_multiple)),
            "histogram_multiple_without_firmware_multiple_rate": float(np.mean(histogram_multiple & ~firmware_multiple)),
            "repeatability_std_median_mm": None,
            "repeatability_zones": None,
            "ground_truth_median_mm": None,
            "reference_samples": None,
            "paired_samples": None,
            "reference_valid_rate": None,
            "mae_mm": None,
            "rmse_mm": None,
            "bias_mm": None,
            "error_std_mm": None,
            "absolute_error_p95_mm": None,
            "outlier_threshold_mm": args.outlier_mm,
            "outlier_rate": None,
            "error_map_file": None,
            "notes": metadata.get("notes"),
        }
        for column, key in FEATURE_COLUMNS.items():
            values = data[key]
            if key != "background_map":
                values = selected_layer(values, hist_index, key, grid_shape)
            if values.shape != grid_shape:
                raise ValueError(f"{key} must match (frames, rows, columns).")
            record[column] = median_or_none(values[roi])

        if static_scene:
            means, counts = zone_means(distance, valid)
            residuals = distance - means
            ss = np.sum(residuals ** 2, axis=0, where=valid, dtype=np.float64)
            variances = np.full(means.shape, np.nan)
            np.divide(ss, counts - 1, out=variances, where=counts > 1)
            record["repeatability_std_median_mm"] = median_or_none(np.sqrt(variances))
            record["repeatability_zones"] = int(np.count_nonzero(counts > 1))

        error_map = None
        if reference is not None:
            reference_mask = roi & np.isfinite(reference)
            paired = valid & reference_mask
            errors = distance.astype(np.float64) - reference
            residuals = errors[paired]
            absolute = np.abs(residuals)
            n_reference = int(reference_mask.sum())
            record.update(
                ground_truth_median_mm=median_or_none(reference[reference_mask]),
                reference_samples=n_reference,
                paired_samples=int(residuals.size),
                reference_valid_rate=residuals.size / n_reference if n_reference else None,
            )
            if residuals.size:
                record.update(
                    mae_mm=float(np.mean(absolute)),
                    rmse_mm=float(np.sqrt(np.mean(residuals ** 2))),
                    bias_mm=float(np.mean(residuals)),
                    error_std_mm=float(np.std(residuals, ddof=1)) if residuals.size > 1 else None,
                    absolute_error_p95_mm=float(np.percentile(absolute, 95)),
                    outlier_rate=float(np.mean(absolute > args.outlier_mm)) if args.outlier_mm is not None else None,
                    error_map_file=f"zone_error_{index:03d}.png",
                )
                error_map = zone_means(errors, paired)[0]
    return record, error_map


def save_plots(records, error_maps, directory):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plots = (
        ("distance_vs_error.png", "ground_truth_median_mm", "bias_mm", "Reference distance (mm)", "Mean signed error (mm)"),
        ("material_vs_snr.png", "material", "histogram_snr_median", "Material", "Median histogram SNR (ratio)"),
        ("angle_vs_amplitude.png", "angle_deg", "amplitude_median_counts", "Incidence angle (degrees)",
         "Median peak amplitude above background (counts)"),
    )
    for filename, x_key, y_key, xlabel, ylabel in plots:
        usable = [row for row in records if row[x_key] is not None and row[y_key] is not None]
        if not usable:
            print(f"Skipped {filename}: no matching metadata and measurements.", flush=True)
            continue
        figure, ax = plt.subplots(figsize=(7.5, 4.5), layout="constrained")
        ax.scatter([row[x_key] for row in usable], [row[y_key] for row in usable])
        if y_key == "bias_mm":
            spread = [row for row in usable if row["error_std_mm"] is not None]
            if spread:
                ax.errorbar([row[x_key] for row in spread], [row[y_key] for row in spread],
                            yerr=[row["error_std_mm"] for row in spread], fmt="none",
                            color="tab:blue", alpha=0.6, capsize=3)
            ax.axhline(0, color="0.4", linewidth=0.8)
        if x_key == "material":
            ax.tick_params(axis="x", labelrotation=25)
        ax.set(xlabel=xlabel, ylabel=ylabel)
        ax.grid(axis="y", alpha=0.25)
        figure.savefig(directory / filename, dpi=160)
        plt.close(figure)

    if error_maps:
        extent = max(float(np.max(np.abs(grid), where=np.isfinite(grid), initial=0)) for _, grid in error_maps)
        extent = extent if extent > 0 else 1.0
        palette = plt.get_cmap("RdBu_r").with_extremes(bad="#e5e7eb")
        for row, grid in error_maps:
            figure, ax = plt.subplots(figsize=(7, 4.5), layout="constrained")
            image = ax.imshow(np.ma.masked_invalid(grid), cmap=palette, vmin=-extent, vmax=extent,
                              interpolation="nearest")
            ax.set(title=f"{row['capture_id']} - mean signed error", xlabel="Column", ylabel="Row")
            figure.colorbar(image, ax=ax, label="Measured minus reference (mm)")
            figure.savefig(directory / row["error_map_file"], dpi=160)
            plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path, help="Analyze one feature NPZ without experiment metadata")
    inputs.add_argument("--manifest", type=Path, help="JSON manifest describing one or more experiments")
    parser.add_argument("--output-dir", type=Path, help="Save results here instead of a dated output folder")
    parser.add_argument("--min-confidence", type=float, help="Optional minimum decoded firmware confidence")
    parser.add_argument("--outlier-mm", type=float, help="Optional absolute error cutoff for outlier rate")
    args = parser.parse_args()
    if args.min_confidence is not None and (not np.isfinite(args.min_confidence) or args.min_confidence < 0):
        parser.error("--min-confidence must be finite and nonnegative")
    if args.outlier_mm is not None and (not np.isfinite(args.outlier_mm) or args.outlier_mm <= 0):
        parser.error("--outlier-mm must be finite and positive")

    try:
        records, error_maps = [], []
        for index, (path, metadata, base) in enumerate(load_runs(args.input, args.manifest), start=1):
            print(f"Analyzing {path}...", flush=True)
            try:
                record, error_map = characterize(path, metadata, base, args, index)
            except (OSError, ValueError, KeyError) as error:
                raise ValueError(f"{path.name}: {error}") from error
            records.append(record)
            if error_map is not None:
                error_maps.append((record, error_map))

        now = datetime.now(JST)
        directory = args.output_dir or OUTPUT_ROOT / f"{now:%Y%m%d}" / f"characterization-{now:%H%M%S-%f}"
        directory.mkdir(parents=True, exist_ok=True)
        save_plots(records, error_maps, directory)
        report = directory / "characterization.csv"
        with report.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=records[0].keys())
            writer.writeheader()
            writer.writerows(records)
        print(f"Saved {report.resolve()}", flush=True)
    except (OSError, ValueError, KeyError, ImportError) as error:
        print(f"TMF8829 characterization: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
