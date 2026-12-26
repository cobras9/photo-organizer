# Photo Organizer v2.3

Full GitHub-ready source package (FastAPI + SQLite + React/TypeScript). Based on the v2.2 backend code supplied in chat; frontend retains the same one-button move-first workflow and independent image tools.

## Change in v2.3

Byte-identical duplicates found by SHA-256 are CUT to a year-based Review folder:

```
OrganizedMedia/
  Review_Duplicates/
    Photos/
      2021/
        IMG_001.jpg
        Conflict_001/
          IMG_001.jpg
      Unknown_Date/
    Videos/
      Unknown_Date/
    non-media/
      Unknown_Date/
```

- Photos use EXIF capture year, never last-modified year. Missing EXIF -> `Unknown_Date`.
- MP4 and non-media files -> `Unknown_Date` because video capture metadata is not implemented.
- Original filename is preserved even if two duplicates have the same name. Numbered `Conflict_001` subdirectories prevent overwrites.
- The target folder is created before CUT; after CUT, size and SHA-256 are checked and the source must be absent.
- New moves are tracked for Undo, provided the old path is still free and the moved file exists.

## Preserved functions

One-button scan + analyze + same-volume CUT, EXIF year sorting, SHA-256 exact duplicate detection, conflict review, non-media checkbox, progress, stop, per-file logs, SQLite, pHash similarity comparison, thumbnail browser, choose keep/move-to-Review, blur score, optional Unsharp Mask copy, and Undo UI.

## Important limitations

- Same-volume CUT only. Different drives are skipped, not copied.
- Duplicate detection checks indexed files and an existing same-name destination. Unindexed files elsewhere in the destination may not be found.
- pHash is an approximate similarity candidate search (default first 2,000 indexed photos), not a full-library guarantee.
- Blur score is a relative edge metric, not a definitive quality judgment.
- Undo does not recover overwritten files from older versions. No automatic permanent deletion.
- ZIP does not contain your SQLite database or photo files.

## Update through GitHub and Windows

1. Back up the current GitHub version and `data/media.db`. Stop the Windows server.
2. Replace project source with this ZIP's `photo-organizer` contents, retaining `.git` and your database backup.
3. Download latest ZIP on Windows. Restore `data/media.db` into the new `data` directory if keeping the old index.
4. From the project root in CMD:

```cmd
cd frontend
npm install
npm run build
cd ..
start-windows.bat
```

5. Visit `http://localhost:8765`. Test with disposable duplicate files on the same Windows drive before running on your library.

## Tests

`python tests/test_duplicate_year.py` checks EXIF year, two identical-name duplicates, `Conflict_001`, move logs and Undo records. Sandbox test substitutes a simulated rename because its filesystem mounts differ; it is not a Windows filesystem integration test.
