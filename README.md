# Photo Organizer - Milestone 1.1

Local-first Windows 10 photo/video inventory. FastAPI + SQLite + React/Vite. **Does not move, rename, delete, or upload original media.**

## What's fixed

JavaScript assets are served with explicit `text/javascript` MIME type, and CSS with `text/css`. This addresses blank dashboards caused by a Windows environment returning `text/plain` for built `.js` files. Also includes a clean React dashboard and build instructions.

## Requirements

- Windows 10 with Python 3.11+ and Node.js LTS/npm installed.
- Git (if updating your repository).
- Private home network only. **No authentication**: any device that can reach port 8765 can view indexed paths and trigger scans. Do not port-forward or expose this service on public networks.

## Update your existing GitHub clone

1. Back up any local edits. Stop the server with Ctrl+C.
2. Copy the contents of this ZIP's `photo-organizer` folder **into your existing repository root**, overwriting tracked project source files. Do not delete your existing `data` directory or `.git` folder.
3. From Windows CMD:

```cmd
cd /d C:\photo-organizer\frontend
npm install
npm run build
cd ..
start-windows.bat
```

4. Open http://localhost:8765 and hard-refresh with Ctrl+Shift+R.
5. In F12 > Network, verify the built JS returns `200` and `Content-Type: text/javascript`.
6. After verifying, publish:

```cmd
git status
git add .
git commit -m "Fix frontend JS MIME type and restore dashboard"
git push origin main
```

If your clone lives elsewhere, replace `C:\photo-organizer` with the actual path. Never overwrite `.git` or a personal media database.

## First test

- In the dashboard, enter a **real Windows folder path**, e.g. `D:\Photos`, one path per line.
- Start with 100-500 photos. Watch scan status and visit http://localhost:8765/api/stats.
- Scan results are saved in `data/media.db` (ignored by Git).
- To access from a Mac on the same home network, find the Windows IPv4 address using `ipconfig` and open `http://WINDOWS-IP:8765`. Restrict Windows Defender Firewall rule to Private networks.

## Known limitations

- Uses file **modification** date, not EXIF capture date.
- No thumbnail browsing, deduplication, similarity detection, or quality scoring yet.
- Existing index entries for removed files are not purged automatically.
- Restarting a scan updates indexed paths but does not resume at the exact interrupted file.
- This is a local prototype, not a backup solution. Windows 10 should be kept protected with ESU or upgraded.

## Milestone 2: EXIF, duplicates and similarity

After a successful folder scan:

1. Click **分析照片 Metadata**. This reads supported image EXIF dates and computes a pHash. The samples table shows capture date, resolution, and paths. This does **not** yet change the main year filter, which still uses file modification time.
2. Click **分析完全重複檔案** to calculate SHA-256 for same-size candidate files. The results show groups of identical bytes, including videos.
3. Review **相似照片候選**. The pHash comparison is heuristic and currently uses a prefix bucket to limit CPU cost, so it can miss matches. No delete or quality ranking is performed.

All analysis writes only to the local SQLite database. **Never delete originals based on an automated similarity score.** HEIC/RAW decoding is not bundled; unsupported files count as analysis errors. Video EXIF is not supported yet.
