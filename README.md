# Photo Organizer v1.8 Diagnostics Hotfix

This is a **non-destructive patch** for the existing v1.8 repository. It does not replace any photo organization, duplicate, blur, EXIF, or similarity feature.

## What it fixes

- A FastAPI unhandled exception previously returned plain text `Internal Server Error` (HTTP 500). The old React API client called `response.json()` blindly, producing `SyntaxError: Unexpected token 'I'`.
- The new backend middleware responds with structured JSON including `request_id`, method, and path. Full Python traceback remains in the Windows server console (not exposed over the LAN).
- The new React API client reads the raw response once and handles JSON, plain text, HTTP errors, and network failures separately.
- A visible error panel shows HTTP status, endpoint, request ID, error message, expandable response and downloadable JSON report. History holds up to 30 errors in memory and can be cleared.

## Apply on Windows CMD

1. Stop `start-windows.bat` with Ctrl+C. Back up your Git repository and `data/media.db`.
2. Extract this ZIP to a temporary folder.
3. From that folder, run:

```cmd
py apply_patch.py C:\photo-organizer
cd /d C:\photo-organizer\frontend
npm run build
cd ..
start-windows.bat
```

4. Open `http://localhost:8765/api/diagnostics/health` to confirm diagnostics enabled.
5. Retry the operation that failed. The Dashboard should display the diagnostic panel. Compare its Request ID with the Windows server console traceback.
6. After testing, use `git status`, `git add .`, `git commit -m "Add structured API diagnostics and error UI"`, `git push origin main`.

The patch creates `.before-debug-fix.bak` copies of `backend/main.py` and `frontend/src/main.tsx`. Do not commit backups or sensitive logs. The diagnostic report may contain local paths and should be reviewed before sharing.

**Note:** This improves diagnosis but does not claim to fix the underlying move error. The Request ID and server traceback will identify whether it is a filesystem permission, SQLite constraint, collision, or other issue.
