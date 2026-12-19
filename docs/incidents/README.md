# docs/incidents — The incident records

System design 4.2.5 and appendix C.8: each alert handled leaves a record here, with its timeline, its cause and what was done; the records are the evaluation chapter's material. Each operation of `docs/runbook.md`, sections 6 to 11, leaves one too, and so does each drill (`docs/drills.md`), named `YYYY-MM-DD-drill-<what>.md`.

## The name

One file per incident: `YYYY-MM-DD-<a few words>.md`, the Malaysian day it began and a few lowercase words joined by hyphens, such as `2026-12-03-oembed-timeouts.md`. A second incident on the same day gets other words.

## What every record holds

- **What happened**: the timeline, each line with its time in Malaysian time (UTC+8): when it began, when the alert came or the report was read, each step taken, when it ended.
- **The cause**, or what is known of it and what is not.
- **What was done**: the commands run (`docs/runbook.md` gives them) and what they printed, cut to what matters.
- **What follows**: what changes, as an issue or a pull request, or "nothing" with the reason.

## What each kind adds

| Kind | Runbook | Adds |
|---|---|---|
| An alert | section 1 | the alert's name and when it fired; the log lines that showed the cause |
| A correction of a wrongly matched fact-check | section 6 | the report (it is kept only 30 days, so copy it), what was checked and why it convinced you, the post, the script's output |
| A personal-data breach | section 7 | what leaked, from where and since when; which keys were rotated; when the Commissioner was told, and when the people concerned were, or why they were not |
| A voiding of suspicious accounts | section 8 | the alert's lines, what the decision rested on (what was checked and why it convinced you), the accounts by id, the script's output |
| A removal of an author's record or a pasted text | section 9 | the report and the day it was received (the removal is due within 21 days), what was checked (the proof post's two conditions, for an author), how many posts were erased, and the script's output with the handle and the text taken out |
| A database restore | section 10 | the backup or the minute restored to, the new database's id, the old and the new contract, the lost entries and the superseded days, the check of each contract on its own, the times of maintenance on and of the merge that reopened the routes, and anything erased since the restore moment that had to be done again or is still open |
| A repair from point-in-time recovery | section 11 | the error, the minute, the documents, the preview's output |
| A drill | `docs/drills.md` | the dependency or the procedure, what was expected and what was seen, with times |

## What a record never holds

The repository is shared with the whole team and kept after the project, so a record holds no personal data (4.1.7, table 4.4):

- no email address and no IP address, of anyone;
- accounts by their id only, never by email or name;
- for a removal, not the removed author's handle, not the removed text, and not the link of the proof post or of an erased post, which would name the author again: the record says that a request was received, checked and carried out, and it must not undo the removal;
- no key, no token and no value of a secret.
