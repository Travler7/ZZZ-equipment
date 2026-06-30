# Repository Guidelines

## Project Structure & Module Organization

This repository contains a Windows desktop tool for equipment enhancement data collection and prediction.

- `desktop_app.py`: main Tkinter desktop application, SQLite access, export logic, and local prediction UI.
- `data/`: runtime SQLite database location, created beside the exe when the app runs.
- `dist/`: PyInstaller output, including `装备强化预测.exe`.
- `build/`: PyInstaller intermediate files.
- `build_exe.ps1`: convenience script for rebuilding the exe.
- `需求.md`, `装备系统.md`: product requirements.
- `DEVELOPMENT_DESIGN.md`, `DEVELOPMENT_DESIGN_REVISED.md`: technical design notes.

No formal `tests/` directory exists yet. Add tests under `tests/` when introducing testable modules.

## Build, Test, and Development Commands

Run the app locally:

```powershell
python desktop_app.py
```

Check syntax/imports without writing bytecode:

```powershell
python -B -c "import desktop_app; print('ok')"
```

Build the Windows executable:

```powershell
pyinstaller --noconfirm --windowed --onefile --name "装备强化预测" desktop_app.py
```

Or run:

```powershell
.\build_exe.ps1
```

## Coding Style & Naming Conventions

Use Python 3.14-compatible code and the standard library when practical. Prefer clear function names such as `export_excel`, `allowed_set`, and `default_export_name`. Use 4-space indentation, type hints for new functions, and short comments only for non-obvious logic.

Keep user-facing text in Simplified Chinese to match the application UI. Preserve UTF-8 encoding for all Markdown and Python files.

## Testing Guidelines

There is no test framework configured yet. For now, run the import check before packaging. When adding tests, use `pytest`, place files under `tests/`, and name them `test_*.py`.

Recommended first tests:

- mask rules for fill/full events
- export filename generation
- Excel file generation
- SQLite event loading and saving

## Commit & Pull Request Guidelines

This workspace currently has no Git history, so no existing commit convention is available. Use concise Conventional Commit-style messages, for example:

```text
feat: add dated export filenames
fix: move export actions into settings menu
docs: add contributor guide
```

Pull requests should include a brief summary, manual test results, screenshots for UI changes, and notes about generated exe changes.

## Security & Configuration Tips

Do not commit personal data from `data/equipment_events.sqlite3`. Treat `dist/` and `build/` as generated artifacts unless a release explicitly requires the exe. Ensure export files use UTF-8 or UTF-8-SIG so Chinese text opens correctly in Excel.
