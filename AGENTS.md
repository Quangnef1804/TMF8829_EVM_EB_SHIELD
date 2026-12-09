# TMF8829 research workflow

Keep the project easy to rerun, change, and understand after the experiment. Add structure as the research needs it.

## Code and experiment layout

- Keep importable algorithms and reusable utilities in `src/`. Keep experiment settings, run orchestration, and experiment-specific reporting outside this directory.
- Put command-line entry points in `scripts/`. Reuse shared algorithms across runs. Temporal analysis reads the capture NPZ directly and prints results in the terminal. Use `configs/` for shared settings when a separate configuration is useful.
- Accept paths, reference distances, zones, and analysis options as command-line arguments for direct capture workflows. Record resolved parameters when exporting a report. Prefer the existing configuration format and dependencies.
- Make pipeline steps independently runnable with explicit inputs and outputs. Prefer descriptive names and small functions. Use type hints and short docstrings where inputs, units, or return values need clarification.
- Use notebooks for exploration. Move stable calculations into importable modules so scripts and notebooks use the same implementation.

## Data and reproducibility

- Preserve raw capture files. Write processed arrays, metrics, and plots to new paths.
- When exporting research artifacts, use distinct run folders under `outputs/YYYYMMDD/<run_id>/` in Japan time. Store the resolved config, command, raw data paths and their version or hash, Git revision and dirty status, relevant package versions, metrics, logs, and figures. Record a seed when the algorithm uses randomness.
- Document units, frame and zone indexing, calibration references, and handling of missing data. Verify calculations that can affect conclusions, especially units, frame alignment, peak selection, and metrics.
- Keep setup and runnable examples in `README.md`. Keep Python dependencies in the root `requirements.txt` with comments grouping them by purpose. Use local run records by default. Treat external trackers, dataset versioning tools, and extra infrastructure as optional when they solve a concrete need.

Write source code, comments, and project notes in English. Discuss the work with the user in Vietnamese.
