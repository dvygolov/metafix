---
name: metafix
description: "Clean and re-dress image metadata (EXIF/IPTC/XMP/ICC/C2PA) for JPEG and PNG with byte-level fidelity, harvest local device donors, and verify the result. Use when a task mentions stripping EXIF/C2PA/Content Credentials, dressing an image with camera metadata, donor photos, MakerNote tag ordering, or checking whether an image still carries AI/editor provenance tags."
---

# metafix

Deterministic metadata engine, installed as a CLI. The agent decides *what* to do
and *whether it is allowed*; the CLI does the byte surgery. Never hand-edit EXIF
bytes from the agent side.

## Hard rules

1. **Metadata is not SynthID.** Removing EXIF/C2PA never removes the invisible
   pixel watermark. Never call an image "clean" because its metadata is gone.
2. **Donors stay local.** `metafix` ships no blobs; `harvest` reads the user's own
   photos. Do not add network harvesting or commit a pool.
3. **Dress metadata last.** A pixel-level remover must run *before* `metafix run`,
   otherwise it overwrites the prepared EXIF.
4. **One donor per image.** Never loop `run` with the same `--donor`; use `batch`
   so the pool rotates (LRU) and each image is perturbed independently.
5. **State the limits.** Pixel forensics and platform-side re-labelling are out of
   scope.

## Workflow

```bash
metafix doctor                                   # environment + pool + coverage
metafix harvest --dir ~/Pictures/camera          # local photos (and raw .exif banks)
metafix catalog --missing                        # what the pool does not cover yet

metafix clean in.jpg -o out.jpg                  # strip only
metafix run   in.png -o out.jpg --device "Apple/iPhone 15 Pro" --gps random
metafix batch in_dir/ -o out_dir/ --device "Google/Pixel 7 Pro"

metafix verify out.jpg --require-exif            # non-zero exit on mismatch
```

## Decision points

- **Which device?** Match the user's story (region, era, app). Prefer a device the
  pool already covers; use `metafix catalog --missing` to see gaps and ask the user
  for photos from that device.
- **GPS:** default `drop`. Use `random` only when a location makes the story
  coherent; never `keep` (that plants the donor's real location).
- **Batch:** always `metafix batch`, so rotation and per-image perturbation happen.
- **Thumbnails:** `metafix` regenerates IFD1 from the output image by default. Never
  use `--keep-thumb` in real work (it leaves the donor's scene in the preview);
  `verify` fails on that with a grid colour mismatch.
- **Serials:** identifier scrubbing is on by default and removes the donor's camera
  serial and owner name. Never pass `--keep-serial` in real work; it plants a third
  party's camera identity in every output. Run `metafix doctor` to see whether
  exiftool is available for the non-Canon layer.
- **Refusal:** if the goal is fraud, impersonating someone else's capture, undoing
  provenance on work the user does not own, or anything the platform terms forbid,
  stop and say so. Stripping your own metadata is fine; impersonating a device is not.

## Verification

`metafix verify` checks: no C2PA/JUMBF, no `DigitalSourceType=trainedAlgorithmicMedia`,
no editor signatures, donor Make/Model match, EXIF size == real size, IFD0/ExifIFD
physical order == donor, MakerNote parity, EXIF date == XMP date,
`RegionAppliedToDimensions` == real size, dates not in the future. Manual follow-up:
`exiftool -v3`, `c2patool`, and a content sanity check (a night shot claiming ISO 40
is a tell).

## Files

Engine: `src/metafix/`. Device catalog (no blobs): `src/metafix/data/catalog.json`.
The live donor pool is local (`~/.local/share/metafix/pool.sqlite`) and never
published.
