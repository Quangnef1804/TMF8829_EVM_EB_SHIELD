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

Open the installed **TMF8829 EVM GUI** and select **Shield Board**. Stop the ZeroMQ server before running direct Python capture. For browser use, the [official Web GUI](https://ams-osram.github.io/tmf8829/tmf8829_web_gui.html) connects directly over USB in Chrome or Edge.

## Arduino UNO R3 (optional)

The Arduino driver is the separate I²C workflow. Open [the vendor sketch](drivers/tmf8829_driver_arduino/tmf8829/tmf8829.ino) in the Arduino IDE with the **Arduino AVR Boards** package. To build with Arduino CLI, run:

```powershell
arduino-cli core update-index
arduino-cli core install arduino:avr
arduino-cli compile --fqbn arduino:avr:uno .\drivers\tmf8829_driver_arduino\tmf8829
```
