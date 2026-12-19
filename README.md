# Photo Organizer | Milestones 1–4 (review-first prototype)

A Windows 10 local-first photo/video organizer with a React dashboard accessible from a Mac on the same private LAN. **It never deletes source files.** All output actions are **verified copies** to a destination you select. Duplicate and similar candidates go into `Review_Duplicates` and `Review_Similar`. You decide what to keep.

## Install / update existing cobras9/photo-organizer

1. Stop the old `start-windows.bat` server (Ctrl+C). Back up `data/media.db` and your existing source code first.
2. Copy the contents of this ZIP's `photo-organizer` folder into your existing repo root. Keep `.git`, your database and any personal files. This version uses `backend/main.py` instead of the old `backend/app/main.py`; the Windows launcher points to the new entrypoint.
3. On Windows **CMD**, from your repository folder:

```cmd
cd /d C:\photo-organizer\frontend
npm install
npm run build
cd ..
start-windows.bat
```

4. Open `http://localhost:8765`. For Mac access, use `ipconfig` to find Windows IPv4, then open `http://WINDOWS-IP:8765` on the same trusted home network. Firewall must be Private only.
5. After testing, run `git status`, `git add .`, `git commit -m "Implement review-first milestones 1-4"`, `git push origin main`.

The startup script installs Python dependencies from `backend/requirements.txt`. Requires Python 3.11+ and Node.js LTS. Database and thumbnail cache are excluded by `.gitignore`.

## Workflow

1. **Scan**: add up to 20 Windows folders (one per line), then click Scan. SQLite persists the index. You can stop and re-run the scan; it revisits files and updates records, rather than resuming at an exact byte offset.
2. **EXIF + pHash**: read EXIF capture dates from supported images, generate perceptual hashes and dimensions. Falls back to file modification date. Some HEIC/RAW files and videos lack supported metadata readers.
3. **SHA-256**: hashes only same-size candidate files. Duplicates are displayed in groups with estimated potential savings. No deletion.
4. **Similar**: thumbnail side-by-side comparison. The resolution-based suggestion is *not* a definitive image-quality judgment; pHash can produce false positives and miss matches.
5. **Preview**: select `organize` (year/month Photos/Videos), `quarantine_duplicates`, or `quarantine_similar`. Enter a destination on a drive with enough free space. The plan shows counts, bytes and sample source/target paths. Same-name collisions are avoided with source-path hash prefixes.
6. **Execute**: only after checking independent backup confirmation. Copies are written to temporary files, SHA-256 verified and renamed into place. Source files remain in their original locations. Existing destination files are not overwritten.
7. **Undo**: moves unchanged output copies into an `Undo_Review` folder (does not delete them). Changed or missing output files are skipped. All operations are logged in SQLite.

## Limitations and safety

- **No login**: do not expose port 8765 to the internet, port-forward, or use public Wi-Fi. Anyone on the reachable network can trigger analysis and copying. This is a private-network prototype, not a hardened service.
- The UI currently shows a bounded set of duplicate/similar candidates; it does not guarantee exhaustive discovery. Similar review candidates are selected only when a close pHash pair has differing resolution. Verify each manually.
- Copying 50,000–200,000 media files may take hours and consume substantial disk space. Start with 100–500 files and test destination capacity.
- Rescanning doesn't automatically remove entries for deleted source paths. Recheck sources before acting. File content can change between preview and execution; the copy process checks file size and SHA-256 of copied bytes but cannot guarantee consistency if a source is being modified concurrently.
- Undo isn't a true rollback of a previous move because originals are never moved. It moves generated copies into Undo_Review, without deleting anything.
- Metadata analysis reads images; thumbnails are cached in `data/thumbs`. The SQLite database and generated thumbnails stay local.
- Video capture metadata extraction and video preview are not yet implemented. Video grouping currently uses file modification time. HEIC/RAW may need codecs.
- The old v1.1/v1.2 media index is migrated when the new backend first runs. Back up `data/media.db` before upgrading.
- Windows 10 should be upgraded or protected by Extended Security Updates.

## API

`GET /docs` provides the API reference. Main endpoints: `/api/scan`, `/api/analyze`, `/api/hash`, `/api/status`, `/api/stats`, `/api/media`, `/api/duplicates`, `/api/similar`, `/api/plan`, `/api/execute`, `/api/operations`, `/api/undo`.
