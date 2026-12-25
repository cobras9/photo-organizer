# Photo Organizer v2.2 (integrated move-first)

Full project ZIP. Windows FastAPI + SQLite backend, React/TypeScript/Vite frontend, Mac browser over LAN.

## Preserved v2.0 workflow
- One button: scan + analyze + CUT, same-volume `os.rename`, no copies.
- JPG/JPEG/PNG -> Photos/EXIF year or Unknown_Date; MP4 -> Videos/Unknown_Date; other files -> non-media (checkbox).
- No auto-delete, no overwrite. Filename conflicts -> Review_Conflicts.
- Progress, stop, persistent job history and per-file error reports.

## New in v2.1
- Auto-create destination/review/conflict folders with `mkdir(parents=True,exist_ok=True)` and check they are directories.
- SHA-256 exact duplicate detection against previously indexed files and same-name destination files. Duplicates are CUT to `Review_Duplicates/<kind>/`.
- Check target size and SHA-256 after move, and verify source no longer exists. Error is logged if verification fails.
- Source/target/status/reason are stored in SQLite. Duplicate file names in review receive a unique prefix.

## Important limitations
- No cross-volume CUT; files on other drives are skipped and logged. To organize multiple drives, run a separate job with a destination on each drive.
- SHA-256 detects **byte-identical** files, not visually similar photos. Existing destination files not indexed by this version and not at the same target name may not be recognized as duplicates. Reindex support is a future improvement.
- MP4 capture date is not read yet. No fallback to file last-modified time.
- The optional tools are newly implemented, not a byte-for-byte restoration of every historic UI or algorithm. Some legacy features such as automatic blur quarantine remain intentionally disabled.
- Ensure an independent backup. Move operations are not automatically reversible. Empty source directories remain.

## Update through GitHub ZIP
1. Back up `data/media.db`, your previous source ZIP and any important photos.
2. Replace project source in GitHub with this ZIP's `photo-organizer/` contents; keep `.git`.
3. Stop the old Windows server. Download latest GitHub ZIP, unzip into a new directory and restore `data/media.db` if needed.
4. In CMD, from the project root:

```cmd
cd frontend
npm install
npm run build
cd ..
start-windows.bat
```

5. Visit `http://localhost:8765`; Mac uses `http://<windows-ip>:8765` if firewall allows.

First test on 10-20 disposable files in source and destination folders on the same drive. Review the per-file log before using a large library.

## Restored optional tools (v2.2)
- Click indexed photos to display thumbnails and pHash similarity candidates. Select the photo to keep, tick the others, and CUT them into `Similar_Review`. Search currently examines up to 2,000 indexed images per query.
- Blur edge-variance score and optional Unsharp Mask JPEG copy in `Enhanced_Review` (never overwrites originals). This is not AI restoration.
- Undo UI for **new v2.2 moves** including one-button organize and Similar Review. Undo only when original path is free and target still exists; no restoration of files overwritten in older releases.
- These tools are separate buttons and do not run automatically.
- Source and destination paths remain visible in the UI.

For a new version, back up `data/media.db` before upgrading; the database is migrated with additional tables. Start with disposable files and verify Undo on Windows.
