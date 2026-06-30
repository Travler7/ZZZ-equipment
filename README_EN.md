# ZZZ Equipment Enhancement Predictor

[简体中文](README.md) | English

> Beta version. An unofficial fan-made equipment enhancement data collection and affix prediction tool for **ZZZ (Zenless Zone Zero)**.

## Overview

The tool records independent enhancement events:

```text
main stat + sub-stats before enhancement -> hit affix
```

It provides a Windows desktop GUI, local SQLite persistence, Excel / JSON / CSV exports, mask visualization, and lightweight local frequency-based prediction.

## Status

Current version: **Beta**

Implemented:

- Desktop GUI for ZZZ equipment enhancement records
- Main stat and sub-stat selection
- Legal hit-affix mask calculation
- Duplicate and conflict validation
- Fill / full enhancement visual distinction
- Crit rate / crit damage hit highlighting
- Row selection highlighting and state restore
- SQLite local persistence
- Export to Excel `.xlsx`, JSON, and CSV
- Date-based export file names
- Record sessions, including starting a new session while keeping historical data
- Top-K local frequency prediction
- Mask visualization and data quality summary

## Tech Stack

- Python 3.14
- Tkinter / ttk
- SQLite
- PyInstaller
- Python standard library exports:
  - `csv`
  - `json`
  - `zipfile` for `.xlsx` OpenXML generation
- `unittest`

## Project Structure

```text
.
├── desktop_app.py              # Main desktop application
├── predictors/
│   ├── __init__.py
│   └── frequency.py            # Local frequency prediction logic
├── tests/
│   └── test_frequency.py       # Unit tests
├── build_exe.ps1               # Local exe build helper
├── requirements.txt            # Build dependency list
├── README.md                   # Chinese README
├── README_EN.md                # English README
└── .gitignore
```

## Run from Source

```bash
python desktop_app.py
```

Runtime data is created locally:

```text
data/equipment_events.sqlite3
```

The app automatically creates a daily record session. The center table shows only the current session by default, while historical data remains in SQLite and is still used by local frequency prediction.

## Run Tests

```bash
python -m unittest discover -s tests
```

## Build a Local exe

Install build dependencies:

```bash
pip install -r requirements.txt
```

Build:

```bash
pyinstaller --noconfirm --windowed --onefile --name "装备强化预测" desktop_app.py
```

Or on Windows PowerShell:

```powershell
.\build_exe.ps1
```

The generated file appears under:

```text
dist/装备强化预测.exe
```

## Disclaimer

This is an unofficial fan-made tool for ZZZ data recording and analysis. It is not affiliated with or endorsed by HoYoverse.
