# TMF8829 EVM EB Shield

Capture multi-zone direct time-of-flight (dToF) measurements over USB-C and inspect saved histograms. Supported grids are 8×8, 16×16, 32×32 and 48×32.

## Windows setup

Run from the project root with Git and Python 3.10.11 or later (Windows x64).

```powershell
python .\drivers\setup_drivers.py
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The setup script downloads the official ams OSRAM drivers to `drivers/` at fixed revisions and reuses existing checkouts. The requirements file installs the USB-C driver wheels and Python dependencies for capture and the ZeroMQ server.

## Capture and view

Connect the Shield with a USB-C data cable and close the evaluation GUI if it is using the board.

```powershell
.\.venv\Scripts\python.exe .\src\data_typec_capture.py --mode 48x32 --frames 1 --output tmf8829_48x32.npz
.\.venv\Scripts\python.exe .\src\histogram_analysis.py --input tmf8829_48x32.npz --zone 3 3
```

Captures are saved under `outputs/YYYYMMDD/` (Japan time). Pass the file path to open an earlier capture. Zone indices are zero-based row and column. The viewer defaults to the last frame.

## Histogram feature maps

Analyze every zone in every saved frame:

```powershell
.\.venv\Scripts\python.exe .\src\histogram_analysis.py --input tmf8829_48x32.npz --maps
```

This writes `tmf8829_48x32_features.npz` alongside the capture. Use `--frame 0` to process one frame, `--raw` to select native bins from a merged capture, or `--plot-maps` to view the last processed frame.

| Maps | Shape in 48×32 mode | Meaning |
| --- | --- | --- |
| `peak_position_map`, `peak_amplitude_map`, `snr_map`, `fwhm_map` | `(N, 32, 48, K)` | Peak index in bins, counts above background, estimated linear SNR, and width in bins. Peaks are ordered by descending amplitude, with up to four saved by default. |
| `background_map`, `peak_count_map` | `(N, 32, 48)` | Median counts per bin and number of peaks passing the thresholds before the saved-layer limit. |
| `firmware_distance_map`, `firmware_confidence_map` | `(N, 32, 48, K_fw)` | Captured distance in mm and decoded confidence in firmware peak order. |

The histogram SNR estimate is the amplitude above background divided by `sqrt(max(background, 1))`. Defaults are `--min-snr 5` and `--min-prominence 3` counts. Missing peaks and widths without two measurable half-height crossings are stored as NaN. Histogram-derived peak indices and widths stay in bins. Firmware confidence is decoded from `snr_raw` using [ams OSRAM AN001096, section 4.6.4.2](https://look.ams-osram.com/m/4e718be661792a2b/original/TMF8829-Host-driver-communication.pdf#page=24).

## Sensor characterization

Preview a feature NPZ without a reference:

```powershell
.\.venv\Scripts\python.exe .\src\sensor_characterization.py --input .\outputs\20261208\tmf8829_48x32_features.npz
```

Create a JSON manifest when measurements and references are available. This example assumes the manifest is saved in `experiments/`. Replace the illustrative reference and conditions with measured values.

```json
{
  "captures": [
    {
      "id": "E01_pom_500mm",
      "features": "../outputs/YYYYMMDD/pom_500mm_features.npz",
      "experiment": "distance",
      "material": "POM",
      "angle_deg": 0,
      "ambient_lux": 350,
      "ground_truth_mm": 500,
      "static_scene": true
    }
  ]
}
```

```powershell
.\.venv\Scripts\python.exe .\src\sensor_characterization.py --manifest .\experiments\characterization.json
```

Paths in the manifest are relative to the manifest file. Ground truth is a measured distance in mm or a `.npy` array of per-zone reference distances `(rows, cols)` or `(original_frames, rows, cols)`. A scalar reference applies to the whole evaluated region. Use a per-zone reference when the distance along each ray differs. NaN entries are excluded from the error metrics. Optional `roi` is `[start_row, stop_row, start_column, stop_column]` with zero-based indices and exclusive stops. Angles are measured from the target surface normal.

The report writes one CSV row per capture and creates the three comparison plots and per-zone mean signed error maps when the required data is available. It reports validity and multi-return rates over the ROI. Error metrics use valid measured/reference pairs. Sample standard deviation describes the signed errors, and repeatability reports the median within-zone standard deviation for static captures with at least two valid frames per zone. Distance plot error bars show sample standard deviation. Error fields stay blank without a reference.

`firmware_peak` and `histogram_peak` select independent layers and default to zero. Optional `period_ms`, `iterations_k`, and `notes` record experiment settings in the CSV. Use `--min-confidence` for an optional firmware confidence cutoff and `--outlier-mm` to count paired absolute errors above that cutoff in mm. Compare capture rows collected under matched conditions when evaluating material, angle, ambient light, or resolution.

## Official EVM GUI (optional)

The [ams OSRAM release repository](https://github.com/ams-OSRAM/tmf8829_evm_gui) contains release notes and the Windows installer. Run this command from the project root after Windows setup:

```powershell
.\.venv\Scripts\python.exe .\tools\setup_gui.py --install
```

Complete the installer prompts. Omit `--install` to only download and verify the installer. The setup can be rerun after cloning the project. The vendor checkout and installer are stored locally under `tools/`.

Connect the Shield directly over USB-C. Start the vendor ZeroMQ server and leave its terminal open:

```powershell
.\.venv\Scripts\python.exe .\drivers\tmf8829_driver_python\tmf8829\zeromq\tmf8829_zeromq_server.py
```

Open **TMF8829 EVM GUI**, select **Shield Board**, choose a single range mode with metric distance output, then open the **Histograms** tab and enable **Run**. Keep the tab and measurement settings fixed while recording. The [vendor guide](https://look.ams-osram.com/m/638e7bef89adadab/original/TMF8829-EVM-UG001071-1-00.pdf) also describes the depth map, 3D scatter, intensity view, and built-in logging.

In another terminal, view the latest frame as it arrives. The Python window shows the selected zone's histogram and firmware peak distances. Close the window or press Ctrl+C to stop. Live view does not write an NPZ.

```powershell
.\.venv\Scripts\python.exe .\src\gui_capture.py --live --zone 3 3
```

To save a capture and inspect it later, run:

```powershell
.\.venv\Scripts\python.exe .\src\gui_capture.py --frames 10 --output tmf8829_gui.npz
.\.venv\Scripts\python.exe .\src\histogram_analysis.py --input tmf8829_gui.npz --zone 3 3
```

The recorder subscribes to the local ZeroMQ data stream and saves complete measurements under `outputs/YYYYMMDD/`. The NPZ includes raw and reference histograms, firmware distance and SNR for the configured peaks, frame counters and host arrival timestamps. Pass `--bin-width-ps` and `--zero-bin` when both calibration values are known. The packets do not include the bin width.

Stop the ZeroMQ server before running direct USB-C capture. The [official Web GUI](https://ams-osram.github.io/tmf8829/tmf8829_web_gui.html) uses a separate direct USB connection in Chrome or Edge.

## Arduino UNO R3 (optional)

The Arduino driver is the separate I²C workflow. Open [the vendor sketch](drivers/tmf8829_driver_arduino/tmf8829/tmf8829.ino) in the Arduino IDE with the **Arduino AVR Boards** package. To build with Arduino CLI, run:

```powershell
arduino-cli core update-index
arduino-cli core install arduino:avr
arduino-cli compile --fqbn arduino:avr:uno .\drivers\tmf8829_driver_arduino\tmf8829
```
