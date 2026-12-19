# Publish to GitHub (cobras9)

1. On GitHub, sign in as `cobras9`, create a new **private** repository named `photo-organizer`. Do not initialize with a README (this project already has one).
2. Extract this ZIP, open a terminal in the extracted `photo-organizer` folder, then run:

```sh
git init
git branch -M main
git add .
git commit -m "Initial Photo Organizer Milestone 1"
git remote add origin https://github.com/cobras9/photo-organizer.git
git push -u origin main
```

GitHub will ask you to authenticate via your configured Git Credential Manager or browser. Do not share your personal access token with anyone.

The `.gitignore` excludes your future photo index database, Python environment and installed dependencies. Do not commit personal photos or local inventory exports.
