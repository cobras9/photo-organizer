# Photo Organizer v2.0: Move-first edition

**IMPORTANT:** This is a focused replacement implementation of the scan/classify/move workflow, not a feature-complete merge of v1.1-v1.9. The older similarity review, blur repair, SHA-256 duplicate workflows and undo UI are **not included** in this build. Keep a copy of your previous GitHub release until they are merged back.

## What it does
- One button: scan, classify, and **CUT** files on the same filesystem (uses `os.rename`, not `shutil.copy`).
- `.jpg`, `.jpeg`, `.png` -> `Photos/<EXIF year>/` or `Photos/Unknown_Date/`.
- `.mp4` -> `Videos/Unknown_Date/` (video capture metadata not yet implemented; no last-modified fallback).
- All other file extensions -> `non-media/` if the checkbox is enabled. If disabled, files remain in the source and are logged as skipped.
- Filename collisions -> `Review_Conflicts/<type>/` with a distinct prefix; no overwrite.
- Cross-volume moves -> **skipped**, with explicit reason in job log. Moving across volumes without a copy is not possible.
- Progress, stop button, per-file moved/skipped/error logs and persistent job history in SQLite.
- Original empty source folders are not removed. Previously indexed paths in `media` are updated for moved files.

## Safety
This version physically relocates originals. Ensure an independent backup before using it with irreplaceable files. Start with 10-20 disposable test files. It does **not** automatically delete files or overwrite collisions. There is no undo UI for these moves yet; consult the move log for source and destination. Do not set the destination inside a source folder if it contains files you still want scanned. Multiple source roots on different drives require destinations on the same corresponding drive or files will be skipped.

## Windows install and GitHub ZIP workflow
1. Commit this project source to your existing GitHub repo (keep `.git` and back up `data/media.db`).
2. Download the latest GitHub ZIP on Windows. Stop the old server before replacing files.
3. Unzip the new source. Copy the old `data/media.db` into the new project's `data` directory if you need to keep the index. Back it up first.
4. In CMD, from the project root:

```cmd
cd frontend
npm install
npm run build
cd ..
start-windows.bat
```

5. Visit `http://localhost:8765` on Windows. From Mac, use `http://<Windows-LAN-IP>:8765` if firewall rules permit.

Backend Python dependencies install through `start-windows.bat`. The frontend `dist` build is not committed. Do not commit `.venv`, `node_modules`, or SQLite DB files.

## Tests
From project root with backend dependencies installed:

```cmd
.venv\Scripts\python.exe tests\test_move.py
```

The test creates temporary disposable files, runs same-volume moves, checks source disappearance, and verifies SQLite logs.
