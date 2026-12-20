# Photo Organizer v1.6 - Move-first Organizer

Designed for Windows 10 with a Mac browser on a trusted home LAN. Focused on **moving** photos and videos, without creating full-size duplicates.

## What changed

- Scans photos/videos from up to 20 Windows folders. Other file types are ignored and left untouched.
- Moves photos to `DESTINATION/Photos/YYYY/filename.ext` and videos to `DESTINATION/Videos/YYYY/filename.ext`.
- Uses EXIF capture date for supported still photos, otherwise file modification date. Videos currently use file modification date.
- **Same-name destinations are overwritten** using `os.replace`, after preview and explicit confirmation. This replaces the previous destination file; the overwritten version **cannot be recovered by Undo**. Maintain a separate backup.
- Only **same-volume** moves are supported. Cross-drive moves are skipped, because they require copying file contents and temporary free space. For a multi-drive library, choose a destination folder on each source drive and run each drive separately.
- Stop and re-scan are supported. A re-scan revisits the tree and updates the index; it is not an exact checkpoint resume.
- Operation history is stored in SQLite. Undo restores non-overwritten moved files when the original path is free; overwritten moves are skipped.
- Old repair and duplicate-analysis workflows are not included in this simplified v1.6 UI.

## Upgrade existing GitHub repo

1. Stop your old server. **Back up** the existing `data/media.db`, your source photos, and your current project.
2. Extract this ZIP and copy the contents of `photo-organizer/` into the existing repository root. Preserve `.git` and `data/media.db`. This release uses `backend/main.py`.
3. Windows CMD:

```cmd
cd /d C:\photo-organizer\frontend
npm install
npm run build
cd ..
start-windows.bat
```

4. Open `http://localhost:8765`. Enter one or more Windows source folders, choose a destination **on the same drive**, scan, preview, confirm backup and move, then execute.
5. Inspect results before pushing:

```cmd
git status
git add .
git commit -m "v1.6 move-first photo and video organizer"
git push origin main
```

## Example

Source `D:\Unsorted\IMG_001.jpg` with year 2021 becomes `D:\OrganizedMedia\Photos\2021\IMG_001.jpg`.
Source `D:\Unsorted\MOV_001.mp4` with year 2022 becomes `D:\OrganizedMedia\Videos\2022\MOV_001.mp4`.
`D:\Unsorted\notes.pdf` remains untouched.

## Important safeguards and limitations

- **Overwrite is destructive to the existing destination file**. It is intentional per v1.6 requirements. The previous version is not kept. Undo cannot recover it. Always back up before using this mode.
- If multiple source folders contain the same filename and year, the last processed file wins. Preview shows the first 50 planned moves; examine destination collisions before proceeding.
- Cross-drive moves are deliberately skipped; no full-size copy is created. The dashboard reports skipped counts.
- Do not include the destination inside a source scan without adding it to the excluded destination list, otherwise already-organized files can appear in the index. The move planner skips paths inside the destination.
- Existing older index entries for missing files remain until rescanned/cleaned; the planner skips missing paths.
- The web service has no authentication. Restrict access to a trusted private LAN, never expose port 8765 to the internet.
- Windows 10 is out of standard support; use extended security updates or upgrade.

## Validation

`npm run build` and a simulated-move integration test pass. The test environment cannot validate Windows filesystem rename semantics, and the test mocks rename because the sandbox uses separate device IDs. **Test with 20–50 disposable media files on your actual Windows drive before moving irreplaceable photos.**
