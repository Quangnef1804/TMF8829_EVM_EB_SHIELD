# TMF8829 EVM EB Shield

<p align="center">
  <img src="reports/Pictures/TMF8829%20Sensor.jpg" alt="TMF8829 EVM Shield board" width="500">
</p>

Capture and analyze multi-zone direct time-of-flight (dToF) measurements from the ams OSRAM TMF8829 EVM Shield. Use Python for direct USB-C capture or record from the vendor GUI. Both routes save data as `.npz` for offline analysis.

| I want to… | Start here |
| --- | --- |
| Install the drivers and take a first measurement | [Quick start](#quick-start) |
| Check the scene live or record through the GUI | [Desktop GUI](#desktop-gui) |
| Replay, compare, or analyze a saved capture | [Histogram analysis](#histogram-analysis) |
| Find the methods and results behind the report | [Experiments](#experiments) |
| Check supported modes and command options | [Capture reference](#capture-reference) |
| Find datasheets, hardware documents, and papers | [References](#references) |

## Quick start

Run these commands in PowerShell from the project root on **Windows x64**, with Git and Python 3.10.11 or later.

```powershell
python .\drivers\setup_drivers.py
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
```

Connect the Shield with a USB-C data cable. If the GUI server is running, stop it before direct capture so Python can open the device. Capture one 8×8 frame, then open the histogram at zero-based zone `[3, 3]`.

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8 --frames 1 --output capture.npz --no-plot
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input capture.npz --zone 3 3 --frame 0
```

Captures are saved under `outputs/YYYYMMDD/` using Japan time. A filename alone resolves to the current directory first, then today's output folder. For an older capture, pass its path to `--input`.

## Desktop GUI

Install the vendor GUI once, then start the USB-C ZeroMQ server in its own PowerShell window.

```powershell
.\.venv\Scripts\python.exe .\tools\setup_gui.py --install
.\.venv\Scripts\python.exe .\drivers\tmf8829_driver_python\tmf8829\zeromq\tmf8829_zeromq_server.py
```

Open **TMF8829 EVM GUI**, select **Shield Board**, and check for **Connected**. Choose a single-range mode with metric distance output, open **Histograms**, and turn on **Run**. In a second terminal, choose recording or a live plot.

```powershell
.\.venv\Scripts\python.exe -m scripts.gui_capture --frames 20 --output gui_capture.npz
.\.venv\Scripts\python.exe -m scripts.gui_capture --live --zone 3 3
```

For the Arduino Uno connection and its separate server, see Chapter 2 of the [internship report](#author-and-report).

## Histogram analysis

| Task | Options for `scripts.histogram_analysis` |
| --- | --- |
| Inspect the first frame and its peak timing | `--input capture.npz --zone 3 3 --frame 0` |
| Replay a sequence with a frame slider | `--input capture.npz --zone 3 3 --play --fps 5` |
| Export and preview feature maps | `--input capture.npz --maps --plot-maps` |
| Inspect peak persistence and range repeatability | `--input capture.npz --series --zone 3 3 --plot-maps` |

Use the commands from the project root. Saved frame indices and zone coordinates start at zero. Feature maps are written as `*_features.npz` beside the input. Playback shows the closest retained peak separation in ps when bin-width metadata is available.

The single-frame plot marks the time from bin 0 to the peak below the x-axis. The peak annotation also shows the full width at half maximum (FWHM) in bins.

### Compare captures

```powershell
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --compare POM pom.npz --compare PE pe.npz --compare PP pp.npz --zone 3 3
```

The overlay uses the median count per bin across each capture. Use `--frame N` for one frame, append a row and column to a `--compare` entry for a per-file zone, or add `--normalize` to compare shapes. Add `--no-plot` for terminal metrics. Compare absolute counts under matching bin widths and acquisition settings.

Matching grids use bin indices by default. Different grids use ps when bin widths are available. Set `--axis ps` to request the time axis directly. The time axis starts at bin 0 unless every capture has a calibrated zero. Use `--raw` when native histogram bins are available.

## Experiments

The numbering below follows the [English internship report](#author-and-report).

| Experiment | Question | Workflow |
| --- | --- | --- |
| **1** | How do timing and repeatability change from 8×8 to 48×32? | [Temporal characteristics](#temporal-characteristics) |
| **2** | How much do histograms affect the rate and completeness of capture? | [Data transfer limitations](#data-transfer-limitations) |
| **3** | Which parts of an indoor scene are recognizable at 48×32? | [Indoor scene inspection](#indoor-scene-inspection) |

### Temporal characteristics

The report compares both modes on a 10 mm POM target at nominal distances of 200, 400, and 600 mm. Each run has 30 frames. Configurations A and B use 33 ms / 1,800k and 330 ms / 500k iterations, respectively.

```powershell
.\.venv\Scripts\python.exe -m scripts.temporal_analysis --input capture.npz --zone 3 3
```

For the report's 48×32 captures, use `--zone 15 23`. Add `--frame 0` for one frame or `--per-frame` for individual results. The report gives peak timing and equivalent round-trip time of flight (ToF) in ps, bin width, full width at half maximum (FWHM), host frame rate, and decode time. Absolute ToF from a histogram requires a calibrated `--zero-bin`. Supply `--reference-mm` to compare against a measured distance. `--temporal` prints timing after a new histogram capture.

### Data transfer limitations

Keep the period, iteration count, and requested number of frames fixed across the four mode and data combinations. Repeat at other periods with distinct filenames.

```powershell
$periodMs = 1000
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8   --data distance  --frames 30 --period-ms $periodMs --iterations 500 --transfer-report --no-progress --output "transfer_8x8_distance_${periodMs}ms.npz"
.\.venv\Scripts\python.exe -m scripts.capture --mode 8x8   --data histogram --frames 30 --period-ms $periodMs --iterations 500 --transfer-report --no-progress --output "transfer_8x8_histogram_${periodMs}ms.npz"
.\.venv\Scripts\python.exe -m scripts.capture --mode 48x32 --data distance  --frames 30 --period-ms $periodMs --iterations 500 --transfer-report --no-progress --output "transfer_48x32_distance_${periodMs}ms.npz"
.\.venv\Scripts\python.exe -m scripts.capture --mode 48x32 --data histogram --frames 30 --period-ms $periodMs --iterations 500 --transfer-report --no-progress --output "transfer_48x32_histogram_${periodMs}ms.npz"
```

The report measures complete driver records delivered to Python. It shows bytes per frame (including record headers and footers), receive rate, host FPS, frame intervals, Python decode time, and estimated counter gaps. If a run stops early, it saves the completed measurements and reports the error. To inspect an existing capture, use `scripts.capture --input CAPTURE.npz --transfer-report`. The original Exp 2 captures use the `e03_*.npz` filenames cited in the report.

### Indoor scene inspection

In the report, this experiment uses the desktop GUI at 48×32 to inspect a nearby target against the room background. Use **2D Depth Map**, **2D Intensity Image**, and **3D Scatter Plot** for the same scene. The 3D **Maximum Distance** control sets the displayed range of the z-axis.

<details>
<summary>Record a stationary scene for offline analysis</summary>

```powershell
.\.venv\Scripts\python.exe -m scripts.capture --mode 48x32 --data histogram --frames 25 --period-ms 3000 --transfer-report --output room_48x32.npz
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input room_48x32.npz --series --zone 15 23 --plot-maps
.\.venv\Scripts\python.exe -m scripts.histogram_analysis --input room_48x32.npz --zone 15 23 --play
```

Sequence analysis shows the detection rate, closest-pair separation, first-frame distance map, and distance repeatability for firmware return 1. Use `--match-bins N` for the peak-matching tolerance and `--max-peaks N` to cap retained peaks.

</details>

## Capture reference

Select `--mode` for direct USB-C capture. For GUI capture, select the mode in the application.

| Mode | Zones | Saved bins per zone | Default USB-C period |
| --- | ---: | ---: | ---: |
| `8x8` | 64 | 256 | 300 ms |
| `16x16` | 256 | 64 | 300 ms |
| `32x32` | 1,024 | 64 | 3,000 ms |
| `48x32` | 1,536 | 64 | 3,000 ms |

Timing uses the width stored in the capture. The Exp 1 files use 200 ps/bin in 8×8 and 800 ps/bin in 48×32. If an older file has no bin-width metadata, pass `--bin-width-ps` to temporal analysis.

| Option | Use |
| --- | --- |
| `--frames N`, `--output NAME.npz` | Set the measurement count and output filename. |
| `--period-ms N`, `--iterations N` | Set the USB-C measurement period in milliseconds and iterations in thousands. |
| `--data distance`, `--data histogram` | Select distance only or distance plus histograms. The latter is the default. |
| `--zone ROW COL` | Select a zero-based row and column. |
| `--no-plot`, `--no-progress` | Print without opening a plot or suppress per-frame capture progress, respectively. |

## Repository layout

| Path | Contents |
| --- | --- |
| [`scripts/`](scripts/) | Command-line entry points for capture, and histogram and temporal analysis |
| [`src/`](src/) | Reusable acquisition, decoding, analysis, and visualization |
| [`drivers/`](drivers/) | Installer for the vendor Python and Arduino drivers |
| [`tools/`](tools/) | Vendor GUI installer |
| [`references/`](references/) | Datasheets, application notes, and research papers |
| `outputs/YYYYMMDD/` | Local captures, processed arrays, and figures |

## Author and report

| Field | Details |
| --- | --- |
| **Author** | Quang Anh Pham |
| **University** | [Vietnam Japan University](https://vju.ac.vn/en/home/), Vietnam National University, Hanoi |
| **Graduate program** | [Master's Program in Computer Science and Engineering](https://vju.ac.vn/thac-si-khoa-hoc-va-ky-thuat-may-tinh/) |
| **Report** | [English report (PDF)](reports/EXPERIMENTAL%20EVALUATION%20OF%20THE%20TMF8829_EVM_EB_SHIELD%20SENSOR%20REPORT.pdf), [Vietnamese report (Word)](reports/OMI%20LAB%2C%20NAIST%20B%C3%81O%20C%C3%81O%20TH%E1%BB%B0C%20T%E1%BA%ACP_VIE_NEW.docx) |

## References

Source catalogs are the [TMF8829 product page](https://ams-osram.com/products/sensor-solutions/direct-time-of-flight-sensors-dtof/ams-tmf8829-48x32-multi-zone-time-of-flight-sensor) and the [TMF8829 EVM Shield page](https://ams-osram.com/products/boards-kits-accessories/kits/ams-tmf8829-evm-eb-shield-evaluation-kit).

### TMF8829 documentation

- **[1]** ams-OSRAM AG, “TMF8829,” datasheet DS001140, ver. 2-00, Nov. 12, 2025. [Local PDF](references/TMF8829_DS001140_2-00.pdf) · [Official source](https://look.ams-osram.com/asset/8da17612-465c-40aa-923f-32bbc82cc400/TMF8829-Time-of-flight-sensor.pdf)
- **[2]** ams-OSRAM AG, “TMF8829 host driver communication,” Appl. Note AN001096, ver. 3-00, Feb. 17, 2026. [Local PDF](references/TMF8829_Host_Driver_Communication_AN001096_3-00.pdf) · [Official source](https://look.ams-osram.com/asset/85e32682-7d03-486a-ae42-fb7b75382e66/TMF8829-Host-driver-communication.pdf)
- **[3]** ams-OSRAM AG, “TMF8829 EVM,” user guide UG001071, ver. 2-00, Jan. 21, 2026. [Local PDF](references/TMF8829_EVM_UG001071_2-00.pdf) · [Official source](https://look.ams-osram.com/m/638e7bef89adadab/original/TMF8829-EVM-UG001071-2-00.pdf)
- **[4]** ams-OSRAM AG, “TMF8829 Shield board schematic and layout,” Appl. Data AD001028, ver. 1-00. [Local PDF](references/TMF8829_Shield_Board_Schematic_Layout_AD001028_1-00.pdf) · [Official source](https://ams-osram.com/documents/25897480/25897492/TMF8829_Shield_Board_Schematic_Layout_AD001028_1-00)
- **[5]** ams-OSRAM AG, “TMF8829 optical design guide,” Appl. Data AD001029, ver. 1-00, Oct. 24, 2025. [Local ZIP](references/TMF8829_Optical_Design_Guide_AD001029_1-00.zip) · [Official source](https://ams-osram.com/documents/25897480/25897492/TMF8829_Optical_Design_Guide_AD001029_1-00)
- **[6]** ams-OSRAM AG, “ToF sensors CAD libraries,” Appl. Data AD001010, ver. 2-00. [Local ZIP](references/ToF_Sensors_CAD_Libraries_AD001010_2-00.zip) · [Official source](https://ams-osram.com/documents/25897480/25897492/ToF_Sensors_CAD_libraries_AD001010_2-00)
- **[7]** ams-OSRAM AG, “TMF8829 block diagram,” BD001040, ver. 1-00. [Local JPG](references/TMF8829_Block_Diagram_BD001040_1-00.jpg) · [Official source](https://look.ams-osram.com/transform/8ab5073e-ea2a-46cb-9692-dce25c50e886/TMF8829-BD001040-1-00)
- **[8]** ams-OSRAM AG, “GitHub repositories for TMF8829,” ver. 1.0.2. [Local MD](references/TMF8829_Driver_GitHub_1-0-2.md) · [Official source](https://ams-osram.com/o/download-server/document-download/download/100295152)
- **[9]** ams-OSRAM AG, “TMF8xxx firmware download guide,” ver. 3, TMF8829 section. [Local MD](references/TMF8xxx_Firmware_Download_Guide_v3.md) · [Official source](https://ams-osram.com/o/download-server/document-download/download/107814920)
- **[10]** ams-OSRAM AG, “TMF8xxx longevity,” Tech. Note PD001078, ver. 1-00, Oct. 21, 2025. [Local PDF](references/TMF8xxx_Longevity_PD001078_1-00.pdf) · [Official source](https://look.ams-osram.com/m/557c75b62f3359de/original/TMF8XXX-Longevity-PD001078-1-00.pdf)
- **[11]** ams-OSRAM AG, “Certificate of RoHS and HF compliance: Fresnel, TMF8829-1A,” RC001065. [Local PDF](references/TMF8829_RoHS_HF_Compliance_RC001065.pdf) · [Official source](https://look.ams-osram.com/m/1b996db54779802c/original/Certificate-of-RoHS-and-HF-Compliance-TMF8829-RC001065.pdf)
- **[12]** UL Solutions, “Aspect certificate of conformity: TMF8829,” Cert. US-45517-UL, Aug. 11, 2025 (ams OSRAM file CERT0006, ver. 1.00). [Local PDF](references/TMF8829_Laser_Safety_Certificate_CERT0006_1-00.pdf) · [Official source](https://look.ams-osram.com/m/48d5b693c2a0a9f1/original/TMF8829-Laser-Safety-Certificate-CERT0006-1-00.pdf)

### Related dToF application notes

- **[13]** ams-OSRAM AG, “Angle measurement and keystone correction using dToF sensor,” Appl. Note AN001088, ver. 1-00, May 5, 2025. [Local PDF](references/dToF_Angle_Measurement_and_Keystone_Correction_AN001088_1-00.pdf) · [Official source](https://look.ams-osram.com/asset/7b238240-2430-4441-b60b-7b4925d7c074/Angle-measurement-and-keystone-correction-using-dToF-sensor.pdf)
- **[14]** ams-OSRAM AG, “Presence and speed detection with dToF,” Appl. Note AN000606, ver. 2-00, Apr. 7, 2025. [Local PDF](references/dToF_Presence_and_Speed_Detection_AN000606_2-00.pdf) · [Official source](https://look.ams-osram.com/asset/c4e9efa0-8111-4914-9d05-214de547ab89/Presence-and-Speed-detection-with-dToF.pdf)
- **[15]** ams-OSRAM AG, “Vertical measurement methods using direct time-of-flight (dToF) sensors,” Appl. Note AN001102, ver. 1-00, Dec. 19, 2025. [Local PDF](references/dToF_Vertical_Measurement_Methods_AN001102_1-00.pdf) · [Official source](https://look.ams-osram.com/asset/dea66130-0e72-4e3a-ae79-58502a03f5ff/Vertical-measurement-methods-using-direct-time-of-flight-dToF-sensors.pdf)

### SPAD and histogram research

- **[16]** A. Gupta, A. Ingle, A. Velten, and M. Gupta, “Photon-flooded single-photon 3D cameras,” in *Proc. IEEE/CVF Conf. Comput. Vis. Pattern Recognit. (CVPR)*, Long Beach, CA, USA, 2019, doi: 10.1109/CVPR.2019.00693. [Local PDF](references/Photon-Flooded%20Single-Photon%203D%20Cameras_2019.pdf) · [DOI](https://doi.org/10.1109/CVPR.2019.00693)
- **[17]** A. Incoronato, M. Locatelli, and F. Zappa, “Statistical modelling of SPADs for time-of-flight LiDAR,” *Sensors*, vol. 21, no. 13, Art. no. 4481, 2021, doi: 10.3390/s21134481. [Local PDF](references/Statistical%20Modelling%20of%20SPADs%20for%20Time-of-Flight%20LiDAR.pdf) · [DOI](https://doi.org/10.3390/s21134481)
