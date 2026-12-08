# Public release checklist

Decisions to lock before publishing this outside the workshop.

## Never ship

- [ ] `donors/index.json` and `donors/blobs/*` — donor metadata carries another
      person's GPS, thumbnail and identifiers. Keep the folder gitignored; ship
      the catalog and the harvester instead.
- [ ] Any API key. `FLICKR_API_KEY` comes from the user's environment.
- [ ] Specific Flickr photo IDs / Commons file URLs pinned in docs — they make
      every install harvest the same templates. Example commands only.

## Ship

- [ ] The deterministic engine (segments / EXIF TIFF / PNG chunks / splice / patch).
- [ ] `src/metafix/data/catalog.json` — plain Make/Model strings, no blobs.
- [ ] The harvester with the `localdir` provider only. Network providers (Flickr,
      Commons) stay out of the public package: keys, ToS, and shared templates.
- [ ] The verifier and the golden tests. Trust comes from the verifier being public.
- [ ] A thin agent skill that orchestrates, not performs, the byte work.

## Provenance sources, ranked (all kept private by the user)

1. User's own photo archive (`--dir`).
2. Flickr API — originals via `url_o` only; derivative sizes are re-encoded and
   lose EXIF. Not bundled; keys and ToS stay with the user.
3. Wikimedia Commons `Taken with <Device>` categories (rate-limited, mixed quality).
4. Camera-sample sites — brittle scraping, check ToS. **Not Instagram**: it strips
   EXIF on upload and scraping breaks ToS/anti-bot.

## Pool hygiene

- [ ] SQLite pool with `uses` / `last_used`; pick least-used, never reuse within N.
- [ ] Dedup by structural fingerprint (tag order + MakerNote brand), not file hash.
- [x] Extended per-image perturbation: dates, SubSec, UUIDs, GPS, `ImageUniqueID`,
      MakerNote `RunTime`, and internally consistent exposure pairs.
- [x] Identifier scrubbing: standard EXIF identity tags, verified per-brand MakerNote
      tables (Canon), and exiftool-discovered values for other brands. Never ship a
      pool whose donors keep their real serials.
- [ ] Per-shot MakerNote perturbation for non-Apple brands (only where the format is
      understood) — still open; identifier scrubbing covers the personal fields.
- [x] Thumbnail policy: regenerate IFD1 from the output image by default (truncate +
      append, no TIFF rebuild); `--drop-thumb` removes it, `--keep-thumb` is debug only.
      `verify` catches a leftover donor preview via a 6x6 colour-grid comparison.

## Stage order

```
pixel remover (optional, CUDA)  ->  metafix clean  ->  metafix run (dress)  ->  metafix verify
```

Anything that re-encodes after dressing destroys the work.

## Honest wording for the README

- Metadata stripping is legitimate (privacy, GDPR, hygiene).
- Impersonating a device / location is deception; document that the operator owns
  the legal and platform risk.
- Say plainly: no SynthID removal, no pixel-forensics erasure, no guarantee that
  a platform will not re-label.
