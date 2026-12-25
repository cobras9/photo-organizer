# Photo Organizer v1.7

Windows 10 + Mac browser, FastAPI + SQLite + React/TypeScript. This version prioritizes **real photo capture dates** and **manual selection of a keeper from similar photos**.

## Install / update your existing repo

1. Stop the old server. Back up `data/media.db`, your source photos, and local edits. Preserve `.git` and `data/media.db` when copying this ZIP into your repo.
2. Open Windows CMD:

```cmd
cd /d C:\photo-organizer\frontend
npm install
npm run build
cd ..
start-windows.bat
```

3. Open `http://localhost:8765`. Use your Windows LAN IP from Mac on the same private network. Do not expose this unauthenticated app to the internet.
4. After testing, `git add .`, `git commit -m "v1.7 EXIF and interactive similar photo review"`, `git push origin main`.

## Workflow

1. Enter source folders and a review destination. Run **重新掃描 EXIF**. Supported still images use EXIF DateTimeOriginal (tag 36867), DateTimeDigitized (36868), then DateTime (306). **No fallback to file modification time**. Missing or invalid EXIF becomes **日期未知**; video dates are also unknown in this version.
2. Run **分析相似照片 pHash**. Pillow + ImageHash compute a 64-bit perceptual hash. Some HEIC/RAW formats may fail without optional codecs; the error counter reports failures.
3. Click a photo. The app shows near matches using Hamming distance (default <=8). You can adjust 0–20. This is a heuristic: different photos can match, and visually similar ones can be missed.
4. Select **保留這張** for one image. Uncheck any candidate you do not want to move. Preview the rest, then confirm independent backup before moving into `ReviewFolder/Similar_Review`.
5. Review the moved files yourself. **No automatic deletion or overwrite.** Moves are restricted to the same drive to avoid needing additional full-size storage. If the review destination is on another drive, the app rejects the plan.

## Important limitations

- The v1.6 general year-folder move/overwrite interface is **not included** in this v1.7 build. The focus is EXIF indexing and interactive similarity review. If you need year sorting again, do not overwrite your only copy of v1.6.
- The app does not yet extract QuickTime/MP4 video creation metadata, parse dates from filenames, or handle all HEIC/RAW codecs. It deliberately leaves unknown dates unclassified rather than guessing 2026.
- Previous v1.6 indexes can contain old years from file modification dates. Run a full EXIF rescan to update each reachable file; missing entries may remain in SQLite until manually cleaned.
- Similarity comparison checks the indexed pHash values and can be slow on 200,000 photos. Start with a smaller library. The interface shows up to 80 matches.
- Review moves are logged in SQLite, but automated undo is not yet exposed. Move files back manually if needed, using their original paths in the plan and log. Preserve an independent backup.
- The thumbnail endpoint serves only indexed photos. The service has no authentication. Restrict it to a trusted home LAN.

## Integrated optional feature toolbox (v1.1-v1.6)

The Dashboard now offers **independent checkboxes**. Only one optional task is selected at a time and nothing runs automatically:

- Organize photos/videos by capture year into `Photos/YYYY`, `Videos/YYYY`, or `Unknown_Date` when capture date is missing.
- SHA-256 exact duplicate analysis.
- Move duplicate candidates to `Review_Duplicates`.
- Laplacian variance blur analysis.
- Unsharp Mask sharpened copies under `Repaired`.
- Move low-score blur candidates to `Ready_For_Deletion/Blurry`.

Optional move operations are preview-first, same-drive only, and require an independent-backup confirmation. Overwrite is **off by default** and requires a separate confirmation because replaced destination files cannot be recovered. These are independent workflows; selecting a checkbox does not start it until you click its action button. pHash similarity review remains a separate interactive workflow.

**Limitations:** the older feature workflows are preserved as optional backend/UI capabilities, not bit-for-bit copies of earlier versions. In particular, blur candidate threshold is currently fixed at 40 for the optional review move, video creation-date extraction is not implemented, and automatic undo for optional moves is not provided. For 50,000-200,000 photos, test performance and results with a small sample first.
