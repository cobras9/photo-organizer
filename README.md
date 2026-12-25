# Photo Organizer v1.9 - Complete GitHub ZIP

**No patch script.** This release is a full-source ZIP, designed for your workflow: update the GitHub repository with the ZIP contents, then download the latest repository ZIP on Windows.

## What changed

- Structured FastAPI HTTP 500 JSON responses, including Request ID and endpoint; Python tracebacks remain in the Windows console.
- React error diagnostics panel: HTTP status, endpoint, Request ID, expandable response, JSON export, clear history. Plain-text `Internal Server Error` no longer causes a misleading JSON syntax error.
- Independent checkbox tools: EXIF scanning, pHash similarity, SHA-256 duplicates, Laplacian blur analysis, sharpened repair copies, year-based photo/video moves, duplicate/blur Review moves.
- EXIF dates never fall back to Last Updated; unknown photo/video dates are placed in `Unknown_Date` when organizing.
- Side-by-side photo similarity review with user-selected keeper and optional move to `Similar_Review`.
- Preview-first, same-volume moves, overwrite OFF by default. Explicit backup and overwrite confirmation required.

## Windows update

1. **Stop the old server completely** (Ctrl+C and close the old command window). Windows `WinError 32` means another process has a file open. Do not run `apply_patch.py`.
2. Back up the existing `data/media.db`, photos and local code edits. Do not overwrite your `.git` folder.
3. Replace the source files in your GitHub repo with this ZIP's `photo-organizer/` contents. Push to GitHub.
4. On Windows download the latest GitHub ZIP, extract into a **new folder** (for example `C:\photo-organizer-v1.9`) rather than overwriting files held by the old process. Copy your backed-up `data/media.db` into the new `data` directory if you want to retain your index.
5. In Windows CMD:

```cmd
cd /d C:\photo-organizer-v1.9\frontend
npm install
npm run build
cd ..
start-windows.bat
```

6. Open `http://localhost:8765/api/diagnostics/health` (expect `{"ok":true,"version":"1.9"}`), then `http://localhost:8765`.

## Important limitations

- The `WinError 32` file lock was caused by the previous patch trying to replace a Python file in use. The new full ZIP avoids patching a live installation, but Windows can still lock files if the old server is running.
- The new error UI makes failures understandable; it does not guarantee that the underlying file move succeeds. If a move fails, compare the Request ID with the Windows console traceback.
- Background job failures are logged to the Windows console and increment the error counter. They do not currently appear as individual entries in the HTTP error panel because they occur after the HTTP request completes.
- A file with an existing destination filename can be overwritten only after explicit confirmation. **The overwritten version cannot be restored**. Keep an independent backup.
- Cross-drive moves are skipped to avoid copying full-size files. Unknown capture dates are not guessed. Some HEIC/RAW codecs and video capture metadata are unsupported.
- The application is for a trusted private LAN only; there is no login authentication. Do not expose port 8765 to the internet.
- The package was built and API smoke-tested in a Linux sandbox, not on your Windows 10 device. Start with 20-50 disposable media files before using it on your full collection.
