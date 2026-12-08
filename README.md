TMF8829 EVM EB SHIELD - USB-C Capture
=====================================

The ams OSRAM TMF8829 is a multi-zone direct time-of-flight (dToF) sensor.
It uses SPADs to accumulate photon returns in time-bin histograms. The sensor
firmware also reports the ranges of detected peaks and their SNR codes.

This project connects a Windows PC to the USB-C port on the EVM Shield. The
bundled ams OSRAM Python driver communicates with the sensor over the Shield's
SPI bridge. The capture script requests up to two firmware peaks per zone and
supports these modes:

  Mode (columns x rows)    Rows    Columns    Histogram bins per zone
  8x8                         8          8                       256
  16x16                      16         16                        64
  32x32                      32         32                        64
  48x32                      32         48                        64

Setup on Windows x64
--------------------
Connect the Shield directly with a USB-C data cable. Close the evaluation GUI
or ZeroMQ server if either is using the board. Run the following from the root
of this project in PowerShell with Python 3.10.11 or later:

  python -m venv .venv
  .\.venv\Scripts\Activate.ps1
  python -m pip install -r requirements.txt

Official drivers
----------------
  drivers/tmf8829_driver_python/   ams OSRAM Python driver, commit cae8ff1
  drivers/tmf8829_driver_arduino/  ams OSRAM Arduino UNO sketch, release v1.2.5

USB-C capture uses the Python driver. To select another checkout, pass its
root with --driver-dir. For Arduino UNO over I2C, the vendor sketch is in
drivers/tmf8829_driver_arduino/tmf8829/.

1. Capture one frame in 48x32 mode
---------------------------------
This command saves the complete measurement and opens the histogram for the
default zone [3, 3]. Add --no-plot to save and print without opening a window.

  python .\src\data_typec_capture.py --mode 48x32 --frames 1 --output tmf8829_48x32.npz

The NPZ file goes to outputs/YYYYMMDD/ using Japan Standard Time, for example
outputs/20261208/tmf8829_48x32.npz. The script creates the date folder on the
first successful capture. Reusing a filename on the same date replaces that
file. Use a distinct filename for each acquisition you want to keep.

2. Visualize the histogram at zone [3, 3]
----------------------------------------
Use src/histogram_analysis.py to inspect saved measurements offline. A
filename opens a matching file in the current directory or today's output
folder. To open an earlier capture, pass its full or relative path.

  python .\src\histogram_analysis.py --input tmf8829_48x32.npz --zone 3 3
  python .\src\histogram_analysis.py --input .\outputs\20261208\tmf8829_48x32.npz --zone 3 3

Zone coordinates are zero-based row and column indices. The plot marks the
largest raw bin and lists the firmware ranges for that zone. Hover over the
plot to read bin counts. Use --zero-bin with a calibrated zero bin to add an
estimated distance axis. If an earlier NPZ contains merged and original bins,
use --raw to display the original histogram.

3. Capture 100 frames and inspect the first
-------------------------------------------
The NPZ stores each frame separately. The viewer defaults to the last frame.

  python .\src\data_typec_capture.py --mode 8x8 --frames 100 --output tmf8829_8x8_100frames.npz --no-plot
  python .\src\histogram_analysis.py --input tmf8829_8x8_100frames.npz --frame 0 --zone 3 3

NPZ contents
------------
  voxel        Raw histogram counts with shape (frames, rows, columns, bins).
  calib        Reference histograms provided by the sensor.
  distance_mm  Firmware range estimates with shape (frames, rows, columns, 2).
  snr_raw      Firmware SNR codes with the same shape as distance_mm.

Unavailable returns are stored as NaN. Each file also records the capture mode,
sensor serial number, frame counters, measurement settings and bin widths.

References
----------
ams OSRAM TMF8829 product information and datasheet:
https://ams-osram.com/products/sensor-solutions/direct-time-of-flight-sensors-dtof/ams-tmf8829-48x32-multi-zone-time-of-flight-sensor

ams OSRAM Python driver:
https://github.com/ams-OSRAM/tmf8829_driver_python

ams OSRAM Arduino driver for the separate Arduino UNO connection:
https://github.com/ams-OSRAM/tmf8829_driver_arduino
