# zune-manager

Automated album loader for the **Zune HD** on Linux — a desktop app and a
command line. Point it at an album folder and it does the whole pipeline:

![zune manager: an album looked up and ready to send](assets/app.jpg)

1. Detects the artist/album from tags (or folder name)
2. Looks up canonical metadata on **MusicBrainz** (correct titles, track order, year)
3. Fetches cover art from the **Cover Art Archive** (falls back to a local `cover.jpg`)
4. **Transcodes FLAC/OGG/etc → MP3 320** (the Zune HD can't play FLAC)
5. Writes clean **ID3v2.3** tags + embedded baseline-JPEG cover + MusicBrainz Artist Id
6. Resets USB / stops the `gvfsd-mtp` auto-mounter, then uploads
7. **Consolidates the artist** — adding an album to an artist already on the
   device won't leave a second "Artist" heading. This is a *safe merge*
   (re-points the new album/tracks to the original artist, then removes the
   empty duplicate). It never deletes an artist object that still owns tracks —
   on the Zune HD that cascade-deletes the music.

## Desktop app

```bash
./install-desktop.sh          # adds “zune manager” to your app grid
```

It builds its own Python environment the first time (and rebuilds it if a
system Python upgrade breaks it), and tells you if ffmpeg, the
XuneSyncLibrary tools or the MTPZ keys are missing. `--remove` uninstalls it.

Drop album folders on the window (or a folder of albums), check each card —
cover, artist, album, year, genre and track titles are all editable, and
**Look up again** searches MusicBrainz with what you typed — then press
**Send to Zune**. Albums go one after another, each with its own progress;
**Prepare only** converts and tags without touching the device, and
**Show log** shows exactly what ran. The top right shows whether the Zune is
plugged in, and **Read library** counts what's on it (read-only).

## Requirements
- The compiled XuneSyncLibrary tools in `XUNE_BUILD`
  (`upload_test_cli`, `delete_artist`, `delete_object`, `set_artist_media_id`).
  Override the path with `export XUNE_BUILD=/path/to/XuneSyncLibrary/build`.
- `~/.mtpz-data` present (MTPZ auth keys for the Zune HD).
- `ffmpeg`/`ffprobe`, and Python `mutagen`.

`./setup-venv.sh` builds `.venv` with mutagen and PySide6 (the desktop
installer runs it for you). Use the venv's Python for the command line:

```bash
./setup-venv.sh
.venv/bin/python zune_add.py "/path/to/album"
```

## Usage
```bash
# Add one album (asks for confirmation after showing the plan)
python3 zune_add.py "/path/to/Artist - Album (2024) [FLAC]"

# No prompt, and preview only:
python3 zune_add.py "/path/to/album" --yes
python3 zune_add.py "/path/to/album" --dry-run

# Replace an album already on the device (clean re-add of the whole artist):
python3 zune_add.py "/path/to/album" --replace

# Overrides when detection/lookup is wrong:
python3 zune_add.py "/path/to/album" --artist "Artist Name" --album "Album Title"
python3 zune_add.py "/path/to/album" --no-online     # trust the existing tags

# Add several albums in a row:
python3 zune_batch.py "/path/AlbumA" "/path/AlbumB" "/path/AlbumC"
```

## Notes / limitations
- Zune HD plays MP3 / WMA / AAC(m4a); FLAC/OGG are transcoded to MP3 320.
- `--replace` deletes the **entire** artist from the device first, so only use
  it when the folder contains everything you want for that artist.
- Artist **background images** are a separate, unsolved problem (the device
  won't fetch them without Zune-account auth); this tool handles music,
  metadata, and album art.

## Files
- `zune_manager_app.py` — the desktop app (PySide6)
- `pipeline.py` — the album steps both front ends share: analyze → stage → send
- `zune_add.py` — the command line
- `zunelib.py`  — device control, MusicBrainz/CAA lookup, conversion, tagging
- `zune_batch.py` — add multiple album folders in one run
- `install-desktop.sh`, `run.sh`, `setup-venv.sh` — app launcher and environment

## Documentation

A landing page and full docs live alongside the code:

- **[index.html](index.html)** — project landing page (open it in a browser).
- **[docs/installation.md](docs/installation.md)** — Linux setup: XuneSyncLibrary, MTPZ keys, mutagen, USB.
- **[docs/user-guide.md](docs/user-guide.md)** — the full workflow, every option, de-dup, batching, troubleshooting.
- **[docs/architecture.md](docs/architecture.md)** — module map, the pipeline, and the device-safety rules.

## Support

zune-manager is a free, open-source side project — a way to keep a discontinued
device genuinely useful. If it saved you an afternoon of fighting MTP and tag
editors, you can support development via:

- **GitHub Sponsors** — https://github.com/sponsors/mnavas
- **PayPal** — https://paypal.me/warionv
- **De Una · Banco Pichincha** — scan [`assets/deuna-qr.png`](assets/deuna-qr.png) with your banking app (Ecuador)

The support options are also on the [landing page](index.html). ¡Gracias!
