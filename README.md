# Photo Organizer v1.5 | Milestones 1–5

Windows 10 local-first media organizer with React/TypeScript UI, FastAPI backend and SQLite index. Mac can access it over a trusted private LAN. **This is a prototype; test with a small folder and an independent backup before using original-file quarantine.**

## Install / upgrade existing cobras9/photo-organizer

1. Stop the old server (`Ctrl+C`). Back up your existing `data/media.db`, your source photos, and any local code edits.
2. Extract this ZIP and copy the **contents** of `photo-organizer` into your existing Git repository root. Keep `.git` and `data/media.db` (do not replace them). The backend entrypoint is now `backend/main.py`; the new `start-windows.bat` uses it.
3. From Windows **CMD**:

```cmd
cd /d C:\photo-organizer\frontend
npm install
npm run build
cd ..
start-windows.bat
```

4. Open `http://localhost:8765`. If connecting from Mac, use the Windows private LAN IPv4 from `ipconfig` (`http://WINDOWS-IP:8765`). Restrict Windows Firewall to Private networks. **No login authentication exists**; never port-forward to the internet.
5. After verifying locally, publish from your existing repo:

```cmd
git status
git add .
git commit -m "Integrate blur detection and quarantine milestone 5"
git push origin main
```

Requires Python 3.11+ and Node.js LTS. Python dependencies are installed by `start-windows.bat`. Node modules and built frontend are not included in the GitHub source ZIP; run `npm install` and `npm run build`.

## Feature workflow

1. **Scan** up to 20 folders. SQLite records file paths, sizes, dates and types. Stop/re-run resumes through a persistent index but rescans the directory tree; it is not an exact checkpoint resume.
2. **EXIF + pHash + Blur**: supported image formats get capture dates, resolution, pHash and a fixed-scale variance-of-Laplacian sharpness score. Low scores indicate *candidates*, not proof of irreparable blur.
3. **SHA-256 duplicates**: hashes files with matching sizes; displays duplicate groups and estimated space savings.
4. **Similarity review**: displays side-by-side thumbnails and pHash distance; candidate search is bounded and may miss matches.
5. **Organize**: dry-run preview then verified copies into `YEAR/MONTH/Photos` and `Videos`. Same-name collisions are avoided with stable path prefixes.
6. **Repair**: for low-score candidates, generates sharpened JPEG *copies* in `Repaired/Enhanced`. Uses Pillow UnsharpMask, not generative AI restoration. Sharpening cannot reliably recover lost detail or prove that a photo is repairable.
7. **Mode B: Blur Quarantine**: preview candidates under a configurable score threshold (default 40). **After independent-backup and original-move confirmations**, copies each original to `Ready_For_Deletion/Blurry`, verifies SHA-256, then removes the source path. This is a move, not permanent deletion. The user must review the isolated originals manually.
8. **Undo**: for quarantine operations, restores original paths from the isolated copy and removes the quarantined copy only after successful SHA-256 verification. For normal copy operations, moves generated copies into `Undo_Review`. SQLite keeps operation logs.

## Important limitations

- **Do not use automatic quarantine on your entire library without calibrating the threshold on 20–50 diverse images first.** Smooth skies, night photos, portraits with intentional background blur, and low-texture images can score poorly despite being valuable.
- The software cannot reliably determine whether blur is irreparable. It quarantines low-score *candidates* according to your selected threshold, not photos proven beyond repair. Review the generated sharpened versions and original candidates before any manual deletion.
- If source and destination are on different drives, moving involves a verified copy followed by removal of the source. Unexpected power loss or file-system errors may leave both copies; operation logs help investigate. Maintain a separate backup.
- If files are actively changing while copied, results may be unreliable. Do not run while photo-import software is writing the same folders.
- HEIC/RAW support depends on installed Pillow codecs. Videos use file modification dates and do not have video thumbnail playback in this version.
- Indexed paths are not automatically purged after files move. Re-scan the source folders after quarantine or undo; missing old entries may remain until future index cleanup support.
- Existing destination files are never overwritten. Failed operations are logged, and undo skips missing or modified files.
- This tool has no authentication, TLS or remote access security. Use only on a trusted home LAN. Windows 10 should be upgraded or covered by Extended Security Updates.

## Testing

From the project root, after installing Python dependencies and `pytest`/`httpx`:

```cmd
py -m pip install pytest httpx
py -m pytest tests -q
```

The included test uses synthetic images to check scanning, blur analysis, quarantine, and undo. It does not validate real-world blur classification accuracy or Windows cross-drive failure recovery.
