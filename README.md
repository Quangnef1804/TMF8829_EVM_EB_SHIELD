# TMF8829 EVM EB Shield

Capture and inspect multi-zone direct time-of-flight (dToF) histograms from the TMF8829 Shield. Supported capture modes are 8×8, 16×16, 32×32, and 48×32.

## Windows setup

Run from the project root with Git and Python 3.10.11 or later on Windows x64.

```powershell
python .\drivers\setup_drivers.py
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
```

## Capture directly over USB-C

Connect the Shield with a USB-C data cable and stop the ZeroMQ server before capturing directly.

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 16x16 --frames 20 --output tmf8829_capture.npz --no-plot
```

The capture is saved under `outputs/YYYYMMDD/` in Japan time. A bare filename falls back to today's output folder. Pass an explicit path to open an older capture.

## Inspect a saved capture

```powershell
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input tmf8829_capture.npz --zone 3 3 --frame 0
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input tmf8829_capture.npz --zone 3 3 --play --fps 5
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input tmf8829_capture.npz --maps --plot-maps
```

Zone coordinates are zero-based row and column indices. Playback keeps a fixed Y-axis scale and supports frame scrubbing. Map extraction writes `*_features.npz` beside the capture with peak position, amplitude, SNR, FWHM, background, peak count, firmware distance, and firmware confidence. Histogram positions and widths are in bins. Firmware distances are in millimeters.

## Capture through the desktop GUI

Run the GUI installer once and complete its prompts. Then start the vendor ZeroMQ server in its own terminal.

```powershell
.\.venv\Scripts\python.exe .\tools\setup_gui.py --install
.\.venv\Scripts\python.exe .\drivers\tmf8829_driver_python\tmf8829\zeromq\tmf8829_zeromq_server.py
```

In the GUI, select **Shield Board**, choose a single range mode with metric distance output, open **Histograms**, and turn on **Run**. Use a second terminal to record an NPZ or open the live viewer.

```powershell
.\.venv\Scripts\python.exe -m scripts.gui_capture --frames 20 --output tmf8829_gui.npz
.\.venv\Scripts\python.exe -m scripts.gui_capture --live --zone 3 3
```

## Temporal analysis in the terminal

Analyze a saved NPZ at one zone across all its frames or select a single frame:

```powershell
.\.venv\Scripts\python.exe -m scripts.temporal_analysis --input tmf8829_capture.npz --zone 3 3
.\.venv\Scripts\python.exe -m scripts.temporal_analysis --input tmf8829_capture.npz --zone 3 3 --frame 0
```

Add `--per-frame` to print every analyzed frame. Use `--temporal` with either capture command to print the same analysis after saving. The capture still contains the entire grid. The selected zone is used for terminal analysis.

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8 --frames 20 --zone 3 3 --output tmf8829_capture.npz --temporal
```

- **Time of flight (ToF):** the report lists the histogram peak time relative to bin 0 and the equivalent round-trip ToF for each firmware return. Calibrated histogram ToF requires a known zero bin from the capture or `--zero-bin`. Supply `--reference-mm` to compare with a measured target distance.
- **Temporal resolution:** the report includes the saved bin width, its nominal range spacing, and the peak's full width at half maximum (FWHM). Supply `--bin-width-ps` if the capture lacks the width and you know the correct value for the selected bins.
- **Temporal performance:** frame rate and intervals use host timestamps. The report estimates missing measurements when the sensor counters form consistent groups and shows Python decode time when it was recorded. Sequence metrics require multiple frames. Unavailable values are displayed as `n/a`.
