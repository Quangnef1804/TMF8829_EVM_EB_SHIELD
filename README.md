# TMF8829 EVM EB Shield

Capture multi-zone direct time-of-flight (dToF) histograms, replay saved frames, and inspect timing in the terminal.

## Windows setup

Run from the project root with Git and Python 3.10.11 or later on Windows x64.

```powershell
python .\drivers\setup_drivers.py
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
```

## Capture directly over USB-C

Connect the Shield with a USB-C data cable and stop the GUI's ZeroMQ server.

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8 --frames 20 --output capture.npz --no-plot
```

Captures go to `outputs/YYYYMMDD/` in Japan time. Pass a file path for an older capture. A bare filename falls back to today's output folder.

## Capture through the desktop GUI

Install the official GUI once, then run the ZeroMQ server in its own terminal.

```powershell
.\.venv\Scripts\python.exe .\tools\setup_gui.py --install
.\.venv\Scripts\python.exe .\drivers\tmf8829_driver_python\tmf8829\zeromq\tmf8829_zeromq_server.py
```

In the GUI, select **Shield Board**, choose a single-range mode with metric distance output, open **Histograms**, and enable **Run**. In a second terminal, choose recording or live view.

```powershell
.\.venv\Scripts\python.exe -m scripts.gui_capture --frames 20 --output gui_capture.npz
.\.venv\Scripts\python.exe -m scripts.gui_capture --live --zone 3 3
```

## Plot a saved histogram

```powershell
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input capture.npz --zone 3 3 --frame 0
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input capture.npz --zone 3 3 --play --fps 5
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input capture.npz --maps --plot-maps
```

Use `--frame` for one frame or `--play` for playback with a frame slider. `--fps` sets playback speed. `--maps` writes `*_features.npz` beside the capture, and `--plot-maps` opens the map preview.

## Compare saved histograms

Run from the project root. Repeat `--compare LABEL NPZ` for each capture. Use a shared `--zone ROW COL` or append `ROW COL` to an individual `--compare` input.

```powershell
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --compare POM pom.npz --compare PE pe.npz --compare PP pp.npz --zone 3 3
```

The comparison overlays the median count per bin across each capture. Use `--frame N` to compare the same saved frame index. Peak markers and metrics come from the displayed trace before normalization. Use `--normalize` to compare curve shapes, `--no-plot` for terminal metrics, or `--raw` to select the native histogram bins when available.

Matching bin grids use bin indices. For different grids, the plot uses each capture's bin width to show time in ns. Use `--axis ns` to select time directly. The plot uses calibrated time of flight when all captures have a calibrated zero. Otherwise the time axis starts at bin 0 for every capture. Compare absolute count amplitudes under matching bin widths and measurement settings.

## Exp 1 — Temporal Characteristics

```powershell
.\.venv\Scripts\python.exe -m scripts.temporal_analysis --input capture.npz --zone 3 3
.\.venv\Scripts\python.exe -m scripts.temporal_analysis --input capture.npz --zone 3 3 --frame 0
```

By default, the report summarizes all frames. Add `--per-frame` to list each one. Add `--temporal` to either histogram capture command to print the report after saving. USB-C capture also accepts `--transfer-report --temporal` to show both reports.

- **Time of flight (ToF):** shows peak time on the histogram axis and equivalent round-trip time for each firmware return. Use a known `--zero-bin` for calibrated histogram ToF and an optional `--reference-mm` to compare with a measured distance.
- **Temporal resolution:** shows bin width, nominal range spacing, and full width at half maximum (FWHM). Supply `--bin-width-ps` when the capture lacks a known bin width.
- **Temporal performance:** shows host frame rate and interval, Python decode time, and estimated missing measurements when the capture contains the required timing or counter data.

## Exp 2 — Before and After Calibration

Capture a flat target near 200 mm, then record separate captures at other measured distances. Keep the same sensor, mode, zone, and measurement settings. Enter your actual distances in millimeters. The values below are examples.

```powershell
.\.venv\Scripts\python.exe -m scripts.temporal_analysis --calibration calibration.npz --calibration-mm 198 --input validation.npz --reference-mm 403 --zone 15 23
```

The report learns median offsets from the calibration capture and scores the same validation frames before and after correction. It shows firmware distance in mm and histogram timing in ns, with bias, MAE, RMSE, standard deviation, and frame counts. With no saved or supplied histogram zero, the before column uses time on the bin axis. Add `--per-frame` to inspect individual errors.

- Frames with multiple candidates are skipped for that signal. For a confirmed firmware return, use `--firmware-return SLOT` (one-based). For a confirmed histogram peak, constrain the search with `--calibration-peak-window START STOP` or `--peak-window START STOP` (zero-based, stop excluded).
- `--frame` selects a validation frame. The offset uses all accepted frames from the calibration capture. Repeat the command for each validation distance.

## Exp 3 — Data Transfer Limitations

Start with a shared period and iteration setting for the four runs below. The capture uses two reported target slots in every run.

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8  --data distance  --frames 20 --period-ms 1000 --iterations 500 --transfer-report --no-progress --output e03_8x8_distance_1000ms.npz
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8  --data histogram --frames 20 --period-ms 1000 --iterations 500 --transfer-report --no-progress --output e03_8x8_histogram_1000ms.npz
.\.venv\Scripts\python.exe -m scripts.capture --mode 48x32 --data distance  --frames 20 --period-ms 1000 --iterations 500 --transfer-report --no-progress --output e03_48x32_distance_1000ms.npz
.\.venv\Scripts\python.exe -m scripts.capture --mode 48x32 --data histogram --frames 20 --period-ms 1000 --iterations 500 --transfer-report --no-progress --output e03_48x32_histogram_1000ms.npz
```

`--data distance` disables histogram output on the sensor. `--data histogram` includes both distances and histograms and is the default. Frame progress is printed by default, including with `--transfer-report`. Use `--no-progress` to remove per-frame logging for transfer benchmarks. `--transfer-report` prints transfer statistics without opening a plot. Decrease `--period-ms` across repeated runs and give each file a distinct name.

The report counts driver record bytes per complete measurement and shows received bytes/s, actual host FPS, frame interval, decode time, and estimated gaps between complete measurements when counters permit. Record sizes include driver-returned frame headers and footers. The received rate measures complete records delivered to Python. An interrupted benchmark saves measurements completed before a read or decode error and reports why the run stopped. To view a saved report, use `-m scripts.capture --input CAPTURE.npz --transfer-report`.

## Exp 4 — High-resolution Indoor Scene Capture

Record a stationary 48x32 scene with histogram output. Use the first saved frame to inspect the scene and the whole sequence to measure repeatability.

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 48x32 --data histogram --frames 25 --period-ms 3000 --transfer-report --output room_48x32.npz
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input room_48x32.npz --series --zone 15 23 --plot-maps
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input room_48x32.npz --zone 15 23 --play
```

`--series` prints peak detection rates, median closest-pair separation, and firmware median, sample standard deviation, and valid-frame rate. `--plot-maps` shows the first frame, sequence distance statistics for firmware return slot 1, and maps of multi-peak rate and closest-pair separation. `--play` marks detected peaks and shows the closest pair for each frame.

- `--match-bins N` sets the bin proximity used to associate peaks across frames in the same zone. The default is one bin. Tracks are ranked by how often they appear.
- `--raw` uses native bins when available. `--max-peaks` caps retained peaks per frame. An absolute histogram time of flight requires a known bin width and a calibrated zero in the selected bins. A peak gap in ns only requires the bin width.

## Capture modes and options

For direct USB-C capture, select `--mode`. For GUI capture, select the mode in the application.

| Mode | Zones | Saved bins per zone | Default USB-C period |
| --- | ---: | ---: | ---: |
| `8x8` | 64 | 256 | 300 ms |
| `16x16` | 256 | 64 | 300 ms |
| `32x32` | 1,024 | 64 | 3,000 ms |
| `48x32` | 1,536 | 64 | 3,000 ms |

Larger grids sample more zones. Read bin width from each capture when comparing timing across modes.

| Option | Meaning |
| --- | --- |
| `--frames N`, `--output NAME.npz` | Set the measurement count and saved filename. |
| `--zone ROW COL` | Select a zone by zero-based row and column. |
| `--period-ms N`, `--iterations N` | Set the USB-C measurement period in milliseconds and iterations in thousands. |
| `--no-plot`, `--temporal`, `--live` | Print a histogram in the terminal, print timing after capture, or open a live histogram from the GUI stream, respectively. |

## Code layout

Run commands from the project root using `python -m scripts.<name>`. The dated folders under `outputs/` contain the saved captures that the analysis commands can read again.

| Module | Responsibility |
| --- | --- |
| `scripts/` | Command-line arguments, workflow, and terminal reports |
| `src/capture_io.py` | Capture paths, compressed NPZ storage, and histogram metadata |
| `src/data_typec_capture.py`, `src/gui_capture.py` | USB-C and desktop GUI acquisition |
| `src/histogram_analysis.py` | Peak detection, per-frame feature maps, and peak repeatability |
| `src/histogram_view.py` | Histogram plots, playback, and map previews |
| `src/temporal_analysis.py` | Time of flight and reference-based calibration |
| `src/transfer_analysis.py` | Receive rate, frame cadence, and sensor-counter gaps |
