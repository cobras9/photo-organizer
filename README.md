# Photo Organizer - Milestone 1

A local-first, **read-only media inventory** for Windows 10, browsable from a Mac on the same home network. This is a prototype, not a backup solution.

## Requirements
- Windows 10 with Python 3.11+ (Python launcher `py`) and Node.js LTS + npm.
- The Windows PC must stay on while the Mac accesses the dashboard.
- Run only on a trusted private network. This prototype has **no authentication**; anyone who can reach port 8765 can see indexed file paths and start scans. Do not port-forward, expose it to the internet, or use it on public Wi-Fi.

## Setup (Windows PowerShell or Command Prompt)
1. Unzip the project to a local folder (e.g. `C:\photo-organizer`).
2. Open a terminal in `frontend` and run:
   ```
   npm install
   npm run build
   ```
3. Double-click `start-windows.bat` at the project root. It creates a Python virtual environment and installs the FastAPI dependencies. Keep the window open.
4. On Windows visit `http://localhost:8765`.
5. In the scan box, replace the example `D:\Photos` with your **real Windows folders**, one per line. Click Start Scan.
6. Find your Windows LAN IPv4 address using `ipconfig` (example: `192.168.1.25`). On your Mac visit `http://192.168.1.25:8765`. If needed, allow Python/port 8765 through Windows Defender Firewall **only for Private networks**. Do not enable Public network access.

## Features
- Scans up to 20 existing folders per job, recursively.
- Indexes common photo and video extensions in `data/media.db` (SQLite).
- Displays counts, sizes, year breakdown, and paginated paths.
- Scan can be stopped. Restarting a scan updates indexed records.
- **Does not modify, move, delete, hash or upload media.**

## Limitations / next milestones
- Dates currently use **file modification time**, not EXIF capture time. This can be inaccurate after copying files.
- Index retains paths for missing/deleted files until a later cleanup feature is added.
- No thumbnail/image previews, deduplication, similarity detection, or quality ranking yet.
- No login/authentication. Protect the home network and the local SQLite database.
- Large scans can take time; inaccessible folders count as errors.
- A process restart does not resume mid-directory; re-scanning is safe and updates existing paths.
- Avoid scanning system directories or network shares you don't trust.

## Development
`cd frontend && npm run dev` serves the React UI for development, but it is not wired to proxy the API. Use `npm run build` then `start-windows.bat` for integrated testing.
