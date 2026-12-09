"""TMF8829 capture paths, NPZ storage, and histogram bin metadata."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from numpy.typing import NDArray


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


def select_histograms(data, raw):
    if "sensor" not in data or data["sensor"].item() != "TMF8829":
        raise ValueError("Select a TMF8829 capture NPZ.")

    stored = data["voxel"]
    if raw and "voxel_raw" in data:
        return data["voxel_raw"], "voxel_raw", stored.shape[-1]
    if raw and "bin_merge_factor" in data and int(data["bin_merge_factor"]) > 1:
        raise ValueError("The file uses merged bins and does not contain the original histogram.")
    return stored, "voxel", stored.shape[-1]


def histogram_timing(data, histogram_key, bins, stored_bins):
    """Return the selected bin width in ps and the saved zero in selected bins."""
    width = float(data.get("bin_width_ps", np.nan))
    if histogram_key == "voxel_raw":
        raw_width = float(data.get("raw_bin_width_ps", np.nan))
        width = raw_width if np.isfinite(raw_width) and raw_width > 0 else width * stored_bins / bins
        return width, np.nan
    return width, float(data.get("zero_bin", np.nan))


@dataclass(frozen=True)
class ZoneHistogram:
    """One zone from a capture, with bin metadata for the selected representation."""

    counts: NDArray
    firmware_mm: NDArray | None
    grid_shape: tuple[int, int, int, int]
    histogram_key: str
    bin_width_ps: float
    bin_width_mm: float
    zero_bin: float

    @property
    def mode(self) -> str:
        return f"{self.grid_shape[2]}x{self.grid_shape[1]}"


def load_zone_histogram(path: Path, zone: tuple[int, int], *, raw: bool = False,
                        include_firmware: bool = False) -> ZoneHistogram:
    """Read histogram data for a zero-based row and column in all saved frames."""
    row, col = zone
    with np.load(path, allow_pickle=False) as data:
        voxel, key, stored_bins = select_histograms(data, raw)
        if voxel.ndim != 4 or any(size == 0 for size in voxel.shape):
            raise ValueError("Expected a nonempty histogram grid (frames, rows, columns, bins).")
        _, rows, cols, bins = voxel.shape
        if not (0 <= row < rows and 0 <= col < cols):
            raise ValueError(f"Zone [{row}, {col}] is outside the {cols}x{rows} grid.")
        width_ps, zero_bin = histogram_timing(data, key, bins, stored_bins)
        width_mm = float(data.get("bin_width_mm", np.nan))
        if key == "voxel_raw":
            width_mm *= stored_bins / bins
        firmware = None
        if include_firmware:
            distance = data["distance_mm"]
            if distance.ndim != 4 or distance.shape[:3] != voxel.shape[:3]:
                raise ValueError("Firmware distances must match the histogram grid.")
            firmware = distance[:, row, col].copy()
        return ZoneHistogram(voxel[:, row, col].copy(), firmware, voxel.shape, key, width_ps, width_mm, zero_bin)
