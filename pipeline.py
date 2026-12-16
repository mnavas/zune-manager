"""pipeline — the album workflow, split into steps the CLI and the app share.

    plan = analyze(folder, artist=None, album=None, genre=None, online=True)
    stage_dir = stage(plan, progress=None)        # convert + tag into a temp dir
    ok = send(plan, stage_dir, replace=False)     # USB reset, upload, safe merge

Everything reports through zunelib.log(), which the app redirects.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field

import zunelib as z


@dataclass
class Track:
    src: str
    pos: int
    title: str
    convert: bool


@dataclass
class AlbumPlan:
    folder: str
    artist: str
    album: str
    genre: str = ""
    year: str = ""
    artist_mbid: str = ""
    cover: bytes | None = None          # baseline JPEG, ready to embed
    cover_source: str = ""              # "Cover Art Archive", "cover.jpg", ""
    tracks: list[Track] = field(default_factory=list)
    matched_online: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def conversions(self) -> int:
        return sum(t.convert for t in self.tracks)


def detect_album(files):
    artists, albums, genres = [], [], []
    for f in files:
        t = z.ffprobe_tags(f)
        artists.append(t.get("album_artist") or t.get("artist", ""))
        albums.append(t.get("album", ""))
        genres.append(t.get("genre", ""))
    return z.most_common(artists), z.most_common(albums), z.most_common(genres)


def track_index(path, fallback):
    t = z.ffprobe_tags(path)
    m = re.match(r"\s*(\d+)", t.get("track", "") or "")
    if m:
        return int(m.group(1))
    m = re.match(r"\s*(\d+)", os.path.basename(path))
    return int(m.group(1)) if m else fallback


def analyze(folder: str, *, artist: str | None = None, album: str | None = None,
            genre: str | None = None, online: bool = True) -> AlbumPlan:
    """Read the folder, look it up online, fetch the cover, build the track plan."""
    folder = os.path.abspath(folder)
    files = z.find_audio(folder)
    if not files:
        raise ValueError(f"No audio files found in {folder}")
    z.log(f"Found {len(files)} audio file(s) in {os.path.basename(folder)}")

    d_artist, d_album, d_genre = detect_album(files)
    plan = AlbumPlan(folder=folder,
                     artist=artist or d_artist or "Unknown Artist",
                     album=album or d_album or os.path.basename(folder),
                     genre=genre or d_genre or "")
    z.log(f"Detected: artist='{plan.artist}'  album='{plan.album}'  genre='{plan.genre or '-'}'")

    # ── Online metadata ──
    mb = None
    if online:
        z.log("Looking up MusicBrainz…")
        mb = z.musicbrainz_lookup(plan.artist, plan.album, expected_tracks=len(files))
        if mb:
            z.log(f"  match: {mb.artist} — {mb.album} ({mb.date})  "
                  f"[{len(mb.tracks)} tracks]  mbid={mb.artist_mbid or '-'}")
            plan.matched_online = True
            if mb.artist and not artist:
                plan.artist = mb.artist
            if mb.album and not album:
                plan.album = mb.album
        else:
            z.log("  no MusicBrainz match — using file tags")
            plan.notes.append("No MusicBrainz match: using the files' own tags.")

    plan.year = (mb.date if mb else "") or (z.ffprobe_tags(files[0]).get("date", "")[:4])
    plan.artist_mbid = mb.artist_mbid if mb else ""
    # Only trust MusicBrainz track titles when the matched edition has exactly
    # as many tracks as we have files (otherwise a deluxe/live/JP edition would
    # overwrite good titles with the wrong ones — keep the file's own title).
    use_mb_titles = bool(mb and len(mb.tracks) == len(files))
    mb_titles = {t["position"]: t["title"] for t in (mb.tracks if use_mb_titles else [])}
    if mb and not use_mb_titles:
        msg = f"MusicBrainz edition has {len(mb.tracks)} tracks, you have {len(files)}: keeping the files' titles."
        z.log(f"  ({msg})")
        plan.notes.append(msg)

    # ── Cover art ──
    fallbacks = [os.path.join(folder, n) for n in ("cover.jpg", "folder.jpg", "Folder.jpg")]
    cover_raw = z.fetch_cover(mb, fallbacks)
    if cover_raw:
        tmp = tempfile.mkdtemp(prefix="zune_cover_")
        made = z.make_baseline_cover(cover_raw, os.path.join(tmp, "_cover.jpg"))
        if made:
            with open(made, "rb") as f:
                plan.cover = f.read()
        shutil.rmtree(tmp, ignore_errors=True)
        from_caa = bool(mb) and not any(os.path.isfile(p) and open(p, "rb").read() == cover_raw for p in fallbacks)
        plan.cover_source = "Cover Art Archive" if from_caa else "folder image"
        z.log(f"Cover art: {'ok' if plan.cover else 'FAILED'} ({len(cover_raw)//1024} KB source)")
    else:
        z.log("Cover art: none found")
        plan.notes.append("No cover art found.")

    # ── Track plan ──
    for i, f in enumerate(sorted(files, key=lambda p: track_index(p, 999)), start=1):
        pos = track_index(f, i)
        tags = z.ffprobe_tags(f)
        title = mb_titles.get(pos) or tags.get("title") or os.path.splitext(os.path.basename(f))[0]
        plan.tracks.append(Track(src=f, pos=pos, title=title, convert=z.needs_conversion(f)))
    return plan


def stage(plan: AlbumPlan, progress=None) -> str:
    """Convert + tag every track into a fresh temp folder; returns its path.
    progress(done, total) is called after each track."""
    out = tempfile.mkdtemp(prefix="zune_add_")
    total = len(plan.tracks)
    z.log("Staging (convert + tag)…")
    for i, t in enumerate(plan.tracks, start=1):
        base = f"{t.pos:02d} - {re.sub(r'[/]', '_', t.title)}.mp3"
        dst = os.path.join(out, base)
        if t.convert:
            if not z.to_mp3(t.src, dst):
                raise RuntimeError(f"conversion failed: {t.src}")
        else:
            shutil.copy2(t.src, dst)
        z.write_id3(dst, title=t.title, artist=plan.artist, album=plan.album,
                    track=t.pos, total=total, year=plan.year, genre=plan.genre,
                    cover=plan.cover, artist_mbid=plan.artist_mbid)
        if progress:
            progress(i, total)
    z.log(f"  staged {total} tracks in {out}")
    return out


def send(plan: AlbumPlan, stage_dir: str, *, replace: bool = False) -> bool:
    """Upload a staged album to the Zune HD and merge any duplicate artist."""
    z.log("Preparing device…")
    if not z.prepare_device():
        raise RuntimeError("Zune HD not ready (connect it and unlock the screen).")
    if replace:
        z.log(f"Deleting existing '{plan.artist}' from device…")
        z.device_delete_artist(plan.artist)
        z.prepare_device()
    z.log("Uploading…")
    rc, out = z.device_upload(stage_dir, timeout=900)
    tail = "\n".join(l for l in out.splitlines()
                     if re.search(r"Upload Complete|Tracks:|error|denied|fail", l, re.I))
    z.log(tail or out[-800:])
    if rc != 0:
        z.log(f"✗ Upload exited {rc}")
        return False
    # If the artist already existed, the uploader made a 2nd artist object.
    # Safely merge (re-point tracks to the original, then drop the empty
    # duplicate) — never deletes music.
    z.log("Consolidating artist (merge any duplicate)…")
    _mrc, mout = z.device_merge_artist(plan.artist)
    for line in mout.splitlines():
        if re.search(r"keeper|re-pointed|nothing to merge|duplicate", line, re.I):
            z.log("  " + line.strip())
    z.log("✓ Done.")
    return True
