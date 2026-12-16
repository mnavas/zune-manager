# Changelog

## v0.2.0

- **Desktop app** (`zune_manager_app.py`, PySide6): drop album folders (or a
  folder of albums) on the window; each becomes a card with its cover and
  editable artist, album, year, genre and track titles. *Look up again*
  re-searches MusicBrainz with what you typed. *Send to Zune* uploads the
  queue one album at a time with per-album progress, then merges duplicate
  artists as before. *Prepare only* (= `--dry-run`), *Replace this artist*
  (= `--replace`, with a confirmation), a log panel, live device status and a
  read-only *Read library* count.
- **Installer**: `install-desktop.sh` adds “zune manager” to the GNOME app
  grid with its own icon and reports missing ffmpeg / XuneSyncLibrary tools /
  MTPZ keys; `run.sh` rebuilds `.venv` if a Python upgrade breaks it;
  `setup-venv.sh` builds it by hand (mutagen + PySide6, `requirements.txt`).
- **`pipeline.py`**: the album steps (analyze → stage → send) moved out of
  `zune_add.py` so the app and the command line share them. The command line
  behaves as before, except that `--artist` / `--album` now win over the
  MusicBrainz spelling instead of being silently replaced by it.
- **MusicBrainz busy answers** (503/429) are retried with a short back-off
  instead of being treated as "no match".

## v0.1.0

First public release.

- **One-command album loader** (`zune_add.py`): detect → MusicBrainz lookup →
  Cover Art Archive → FLAC/OGG/etc → MP3 320 → ID3v2.3 tags + embedded 500 px
  cover → USB upload → automatic artist de-duplication.
- **Safe artist merge** after every upload — re-points a newly-created duplicate
  artist's album + tracks to the original object and removes the empty duplicate,
  so an artist never appears twice. Never deletes an object that still owns tracks.
- **Batch mode** (`zune_batch.py`) — add several album folders in one run with an
  OK / FAIL summary.
- **Options**: `--dry-run`, `--yes`, `--artist`, `--album`, `--genre`,
  `--no-online`, `--replace`.
- **Track-title guard** — MusicBrainz titles are used only when the matched
  edition's track count equals the local file count; otherwise file titles are
  kept (a deluxe/live edition can't clobber the standard tracklist).
- **Linux USB handling** — `USBDEVFS_RESET` + stop `gvfsd-mtp` before uploading,
  and reset again before the post-upload merge to avoid the reconnect wedge.
- **No personal data in the source** — `XUNE_BUILD` defaults via `~` expansion
  and the MusicBrainz User-Agent is overridable with `ZUNE_USER_AGENT`.
- Added a landing page (`index.html`) and full docs (`docs/installation.md`,
  `docs/user-guide.md`, `docs/architecture.md`).
