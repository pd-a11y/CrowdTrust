# baseline/ — QTrust snapshot (read-only)

`qtrust/` holds a cleaned copy of QTrust (Yap, 2026): the extension with its local Flask backend and model code (v1.3.5), and the website (v1.4.0). It is used only to reproduce the baseline; see `docs/baseline/`. What was removed or changed is listed in `qtrust/README.md`.

- Do not edit or refactor it. CrowdTrust code goes in the module folders; copy from here what you need.
- QTrust's Git history is not imported. Every key that appeared in QTrust code counts as leaked.
- QTrust is the previous team's unpublished work. The repository is private (supervisor's decision, 15 Oct 2026); do not copy this folder anywhere public.
- Lint, formatting and tests skip this folder. The secret checks do not.

## Running QTrust from here

Model files and the dataset are not in Git. Copy them from the original QTrust folder into `qtrust/extension/` (Git ignores them there): the four `quantum_*.h5` files, `tokenizer.json` and `Truth_Seeker_DS_With_TimeStamps.csv`. Point QTrust at a separate test Firebase project with the `QTRUST_*` variables in `.env.example`, never at the shared QTrust project.
