#!/usr/bin/env python3
"""
zune-add — add an album folder to the Zune HD, automatically:
  * detects artist/album, looks up canonical metadata on MusicBrainz
  * fetches cover art (Cover Art Archive), embeds a Zune-friendly baseline JPEG
  * transcodes FLAC/OGG/etc -> MP3 320 (Zune HD can't play FLAC)
  * writes clean ID3v2.3 tags (+ MusicBrainz Artist Id)
  * resets USB / clears the gvfs auto-mounter, then uploads

Usage:
  zune_add.py <album-folder> [--replace] [--artist NAME] [--album NAME]
              [--genre G] [--no-online] [--dry-run] [--yes]

The same steps drive the desktop app (zune_manager_app.py); see pipeline.py.
"""
import argparse
import sys

import pipeline
import zunelib as z


def main():
    ap = argparse.ArgumentParser(description="Add an album to the Zune HD (automated).")
    ap.add_argument("folder")
    ap.add_argument("--artist", help="override detected album-artist")
    ap.add_argument("--album", help="override detected album title")
    ap.add_argument("--genre", help="override genre")
    ap.add_argument("--replace", action="store_true",
                    help="delete this artist from the device first (clean re-add)")
    ap.add_argument("--no-online", action="store_true", help="skip MusicBrainz lookup")
    ap.add_argument("--dry-run", action="store_true", help="prepare + show plan, don't upload")
    ap.add_argument("--yes", action="store_true", help="don't prompt for confirmation")
    args = ap.parse_args()

    try:
        plan = pipeline.analyze(args.folder, artist=args.artist, album=args.album,
                                genre=args.genre, online=not args.no_online)
    except ValueError as e:
        sys.exit(str(e))

    z.log("\n=== Proposed upload ===")
    z.log(f"  {plan.artist} — {plan.album} ({plan.year or '?'})"
          f"{'  [genre: ' + plan.genre + ']' if plan.genre else ''}")
    for t in plan.tracks:
        z.log(f"   {t.pos:>2}. {t.title}{'  (→mp3)' if t.convert else ''}")
    if args.replace:
        z.log("  MODE: --replace (delete existing artist on device first)")

    if args.dry_run:
        z.log("\nDry run — staging then stopping (no device upload).")
    elif not args.yes:
        if input("\nProceed? [y/N] ").strip().lower() not in ("y", "yes"):
            z.log("Aborted.")
            sys.exit(0)

    z.log("")
    try:
        stage_dir = pipeline.stage(plan)
    except RuntimeError as e:
        sys.exit(str(e))

    if args.dry_run:
        z.log(f"\nStaged at: {stage_dir}  (inspect, then delete)")
        return

    z.log("")
    try:
        ok = pipeline.send(plan, stage_dir, replace=args.replace)
    except RuntimeError as e:
        sys.exit(str(e))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
