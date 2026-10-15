# QTrust snapshot

A cleaned copy of QTrust (Yap, 2026), Taylor's University, taken on 14 Oct 2026 from the team's local copies. It is kept read-only for the baseline reproduction (milestone 001).

| Folder | Source | Contents |
|---|---|---|
| `extension/` | `QTrust Extension Mark 3 v1.3.6/QTrust Extension Mark 3 v1.3.5/` | Chrome popup (manifest version 1.3.5), local Flask backend (`main.py`), hybrid quantum model code, `chain-service/` (ProximaX) |
| `website/` | `QTrust Website v1.4.0/QTrust/` | React 18 + Vite website (sign-up, account, about) |

The outer folder is labelled v1.3.6, but `manifest.json` says 1.3.5; this snapshot follows the manifest.

## Not included

| Item | Why |
|---|---|
| Firebase service-account JSON (extension folder) | Admin key. It was shipped with every install, so it counts as leaked. |
| `chain-service/.env` | ProximaX private key. ProximaX has stopped operating. |
| `.venv/`, `tf-env/`, `node_modules/` | Installed environments; rebuild from the lock files. |
| `quantum_*.h5` (4 files, 7.6 MB each), `tokenizer.json` (19.9 MB), `Truth_Seeker_DS_With_TimeStamps.csv` (56 MB) | Model weights and data stay out of Git. Copy them in for local runs; Git ignores them. |
| `client/lib/homepage-bg-1.mp4` (about 100 MB) | Over the size limit. The homepage background video does not play. |
| `public/QTrust-Extension.zip`, `public/QTrustExtension/` | Stale v1.0 copies of the extension. |
| `AGENTS.md`, `.cursor/`, `.idea/`, `pglite-debug.log` | Template instructions for AI agents, editor settings, an empty log. |

## Changed

Configuration only; no logic was changed.

| File | Change |
|---|---|
| `extension/firebase_db.py`, `extension/firebase_paths_db.py` | The key file path and database URL come from `QTRUST_CREDENTIALS` and `QTRUST_DATABASE_URL` (added `import os`). |
| `extension/firebase.js` | Configuration values replaced by placeholders. The popup does not use this file. |
| `website/src/lib/firebase.js` | Configuration comes from `VITE_FIREBASE_*` variables in `website/.env` (see `website/.env.example`). |
| `website/client/lib/` six team photos | Replaced by a grey placeholder with the same file name, so the About page still builds. |
| `website/client/lib/banner1.jpg` | Replaced by a placeholder (the original is 6.2 MB, over the 5 MB limit). |
| All text files | Line endings normalised to LF. |

## Known problems

The baseline reproduction log lists 19 limitations (L1–L19), including plain-text passwords (L1), unauthenticated vote requests (L2), the admin key in every install (L5), whole-table database reads (L12) and repeated tweet scraping (L13). They are kept as they are: this is the baseline.
