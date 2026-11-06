# CrowdTrust UI, Pass 7.6

Pass 7.6 puts trial C on every screen and adds the states that the system design and Chapter 4 describe but the screens
did not have yet. Pass 7.1's look and home stay the final design. Trial C kept everything the requirements put on the
first screen and took away noise: fewer rows, fewer filled shapes, nothing said twice.

1. **The post header is one row again.** It keeps its two icon buttons, + and Menu, and each now names itself in a
   tooltip, Check another post and Menu, when the pointer rests on it (400 ms) or it has keyboard focus; the tooltip goes
   when the pointer or focus leaves, or on Escape. Every icon button does the same: Back, Close, Helpful, Not helpful and
   the website's Account. Over a result, the Menu starts with Check another post and ends with Report a problem (FR-CL-8).
2. **The line under a score says what its band means.** Without a fact-check, it is the band's definition from How it
   works (“The evidence doesn't point clearly either way yet.”). While no one has voted, the calibration note follows on a
   muted line of its own (“About half of posts scored near 50 turned out true.”, FR-MS-3); once anyone has voted it doesn't,
   because a blended score is no longer the calibrated model's own (Chapter 4, table 4.5). A fact-check keeps its rating,
   quoted, with Read the fact-check, and its card keeps the publisher, the date and the claim, as table 4.5 says.
3. **Was this explanation helpful?** (FR-CL-7) is the last line of every explanation: the question in muted text and two
   quiet thumb buttons. The answer is kept only as an evaluation measure and never changes a score.
4. **Quieter.** The reason bars are muted ink; the values beside them carry the numbers. Status lines and alerts are ink
   from end to end and never leave one word on a line.
5. **The states the documents describe**: 01b and 01c (nothing to check; over 5,000 characters, UC-01 3a), 04b (X didn't
   respond, post_unreadable with reason unavailable), 09b and 09c (reasons still being worked out, or unavailable,
   reasons_status), 10b (voters divided, low_weight_reason split), 12b (fact-checks not searched yet, fact_check.searched
   false), 19 and 19d (a note for shared computers under Sign out, and Clear data on this device), 25d and 25e (Report a
   problem, and Report sent, FR-CL-8), 22b on the website (a result link with no result, not_found), and the note under Sign
   out on the website's account page (26).

Heights: every result with an explanation grows by 34 px, the helpful line (07, 10, 12, 13, 14 to 17 and the menu over
them). While no one has voted the calibration note keeps its own line, so 05b, 09 and 11 grow by 54 px. 08 grows by 28
px, because its related fact-check card is 6 px tighter. 19 and 19b grow by 80 px (the note under Sign out and Clear
data on this device), the menu sheets 25 and 25b by 96 px (two more rows). On the website, 22 grows by 54 px at 1280 and
60 px at 390 (the helpful line, the calibration note and Report a problem), and 26 by 30 and 26 px (the note). Every
other Pass 7.5 screen keeps its height.

Files: 11 new screens, `01b-nothing-to-check.html`, `01c-too-long.html`, `04b-x-didnt-respond.html`,
`09b-reasons-pending.html`, `09c-reasons-unavailable.html`, `10b-votes-split.html`, `12b-fact-checks-not-searched.html`,
`19d-data-cleared.html`, `25d-report-a-problem.html`, `25e-report-sent.html`, `22b-not-checked.html`, and three new
icons (`flag`, `thumb_up` in both forms, `thumb_down`). Changed: `tokens.css` and `tokens.json` (two tooltip tokens, and
the notes on ink and ink-muted), `components.css` (the rules changed in place are marked Pass 7.6; new styles at the
end), `js/ct.js` (Escape for tooltips), `components.html`, `index.html`, `assets/icons/material-symbols-used.md`, and
every panel screen, because the post header, the app bar and the sheets carry tooltips. On the website, 21, 21b, 22, 24,
26, 26b, 27 and 27b change; 23 and 28 to 28c are the same as in Pass 7.5.

The SVG package was exported again too; its README lists the new and changed files. The CrowdTrust design system holds
the same tokens, components and screens as this package.

Plain HTML and CSS for the CrowdTrust side panel (a Chrome extension) and its companion website, with a little vanilla
JavaScript for the marker glide, the progress bar and Escape on tooltips. No framework and no build step.

Pass 7.1 is the approved Pass 7 plus three fixes: the delete button in 19b is ink, the sample data follows one timeline,
and the privacy notice (14b) and How it works list what is kept. Pass 7.3 added decision D4 (a “False” rating gives 10),
the fuller record on Ethereum and the home field's name. Pass 7.4 filled eight design gaps: the menu, signing in with
email, Your votes, Checked anyway, the website's message for a link it can't read, the website's account page, the
related fact-check's link, and where How your vote is weighted leads. Pass 7.5 closed its open items: Forgot password,
Sign in on the website, the rows of Your votes as links, and the paste box's name.

## Start here

- `index.html` shows every screen: panel states at 360 px under a drawing of Chrome's side panel header, and the website at
  1280 px (half size) and 390 px.
- `components.html` shows every reusable part once, with its states.
- Every screen also opens on its own. In a window wider than 600 px a panel screen frames itself at 360 px.

Everything opens straight from disk in Chrome; no server is needed.

## Using it in the extension

```html
<link rel="stylesheet" href="tokens.css">
<link rel="stylesheet" href="components.css">
<script src="js/ct.js" defer></script>
...
<body class="ct">
```

- Copy `tokens.css`, `components.css`, `js/ct.js` and `assets/fonts/`. `tokens.css` loads the fonts from `assets/fonts/`
  next to it.
- Remove `class="ct-preview"` from `<html>` in the side panel. It only frames the screen files at 360 px for review.
- Every class starts with `ct-`. The markup in a screen file is what the side panel renders for that state.
- The panel is fluid from 320 px. The designs are drawn at 360 px.
- After rendering a new result, call `CT.glide(stripElement)`. When a check starts, call `CT.progress(progressElement)`,
  and call `.finish()` on what it returns when the result arrives. Both are described at the top of `js/ct.js`.
- An icon button carries its name twice: as `aria-label`, and in a `ct-tip` span inside it that is `aria-hidden`. CSS
  shows the span on hover after `--ct-tip-delay` and at once on keyboard focus; `js/ct.js` hides it on Escape. Use
  `ct-tip--end` or `ct-tip--start` for a button near the panel's edge.
- When a thumb is chosen, set its `aria-pressed` to `"true"` and draw it filled (`assets/icons/material/thumb_up-fill.svg`
  and the filled thumb_down), and put “Feedback sent.” in a visually hidden `role="status"` element, as
  `components.html` shows. A second choice replaces the first.
- Manifest icons are `assets/icons/extension/icon-16.png`, `icon-32.png`, `icon-48.png` and `icon-128.png`
  (`icon-128-store.png` has the 96 px artwork with padding, for the Chrome Web Store). The toolbar icon shows the current
  post's band with `chrome.action.setIcon` and `toolbar-fake|uncertain|real-16|32.png`.

## What is in the package

```
README.md                  this file
tokens.css                 design tokens as CSS custom properties, and the Fira Sans @font-face rules
tokens.json                the same tokens in the W3C Design Tokens format (2025.10), generated from tokens.css
components.css             every component; load after tokens.css
components.html            every reusable part, once, with its states
index.html                 gallery of every screen
js/ct.js                   marker glide, progress bar and Escape on tooltips (vanilla JavaScript, no dependencies)
screens/panel/*.html       one file per side panel state, at 360 px
screens/web/*.html         one responsive file per website page, checked at 1280 and 390 px
assets/fonts/              Fira Sans woff2: latin and latin-ext, weights 400, 500 and 700
assets/logo/               the mark, the app icon (and a simpler 16 px drawing) and the lockup, as SVG
assets/icons/extension/    extension and toolbar icons as PNG
assets/icons/material/     the Material Symbols used, as SVG
assets/icons/material-symbols-used.md   the list of Material Symbols names, forms and where each is used
licenses/                  Fira Sans (SIL Open Font License 1.1) and Material Symbols (Apache 2.0)
```

## Screens and states

Heights are measured in Chromium at 360 px wide. The budget for a default panel state is 700 px including Chrome's
40 px side panel header, so the panel content can be up to 660 px. A state with a sheet is shown in a 700 px window,
where the sheet sits at the bottom of the panel, as it will in the extension.

| File | State | What it shows | Height at 360 px (content + Chrome's header) |
|---|---|---|---|
| `screens/panel/01-no-post-selected.html` | 01 No post selected | Toolbar icon clicked with no post open. | 352 + 40 = 392 |
| `screens/panel/01b-nothing-to-check.html` | 01b Nothing to check | Check chosen with the box empty. | 408 + 40 = 448 |
| `screens/panel/01c-too-long.html` | 01c Too long to check | Check chosen with a whole article pasted, 5,196 characters. | 408 + 40 = 448 |
| `screens/panel/02-right-click.html` | 02 Right-click on a post | The menu item on a post on X; the panel opens straight into 03 on that post. | Illustration, 800 px wide |
| `screens/panel/03-checking-first-seconds.html` | 03 Checking, first seconds | Sample B, about 1 second into its first check on 12 Oct. | 190 + 40 = 230 |
| `screens/panel/04-couldnt-read.html` | 04 Couldn’t read the post | A link to a private or deleted post. | 382 + 40 = 422 |
| `screens/panel/04b-x-didnt-respond.html` | 04b X didn’t respond | A link to a public post, Sample D’s, pasted while X wasn’t responding. | 382 + 40 = 422 |
| `screens/panel/05-no-checkable-claim.html` | 05 No checkable claim | Sample C, a personal update. | 252 + 40 = 292 |
| `screens/panel/05b-checked-anyway.html` | 05b Checked anyway | Sample C on 13 Oct after Check anyway on 05: scored, and marked so. | 671 + 40 = 711 |
| `screens/panel/06-scoring.html` | 06 Scoring | Sample B, about 4 seconds into its first check on 12 Oct. | 218 + 40 = 258 |
| `screens/panel/07-fact-check-applies.html` | 07 Fact-check applies | Sample A after the 13 Oct recheck matched Sample Fact Desk’s rating. | 533 + 40 = 573 |
| `screens/panel/07d-how-this-score-was-built.html` | 07d How this score was built | Details behind 07: Sample A. | 644 + 40 = 684 |
| `screens/panel/08-related-fact-check.html` | 08 Related fact-check, not applied | Sample B on 13 Oct, with a related fact-check from 3 Oct. | 680 + 40 = 720 |
| `screens/panel/09-mostly-machine.html` | 09 Mostly machine | Sample B on 12 Oct, before anyone has voted. | 623 + 40 = 663 |
| `screens/panel/09b-reasons-pending.html` | 09b Reasons still coming | Sample B on 12 Oct: the score came back before its reasons, which fill in when ready. | 523 + 40 = 563 |
| `screens/panel/09c-reasons-unavailable.html` | 09c Reasons unavailable | Sample B on 12 Oct: its reasons couldn’t be worked out, so the band’s definition explains the score. | 539 + 40 = 579 |
| `screens/panel/10-crowd-has-a-say.html` | 10 Crowd has a say | Sample D on 13 Oct: voters at medium weight, before you vote. | 603 + 40 = 643 |
| `screens/panel/10b-votes-split.html` | 10b Votes split | Sample D earlier on 13 Oct, while its voters disagreed, before you vote. | 603 + 40 = 643 |
| `screens/panel/11-pasted-text.html` | 11 Pasted text | Sample B’s wording pasted from a chat on 13 Oct. | 593 + 40 = 633 |
| `screens/panel/11d-how-this-score-was-built.html` | 11d How this score was built | Details behind 11: pasted text. | 641 + 40 = 681 |
| `screens/panel/12-waiting-for-fact-check.html` | 12 Waiting for a fact-check | Sample B on 13 Oct, signed in. | 603 + 40 = 643 |
| `screens/panel/12b-fact-checks-not-searched.html` | 12b Fact-checks not searched yet | Sample B on 13 Oct, signed in, after the search for fact-checks timed out. | 619 + 40 = 659 |
| `screens/panel/13-score-changed.html` | 13 Score changed since last view | Sample B after Sample Fact Desk’s fact-check on 14 Oct. | 627 + 40 = 667 |
| `screens/panel/14-sign-in.html` | 14 Vote, signed out | Sample B on 13 Oct: Real tapped while signed out. | Sheet 210 px, shown in a 700 px window |
| `screens/panel/14b-privacy-notice.html` | 14b Privacy notice | First sign-up on 13 Oct, after choosing Google or email. | Sheet 440 px, shown in a 700 px window |
| `screens/panel/14c-sign-up-email.html` | 14c Sign up with email | Use email chosen, privacy notice agreed. | Sheet 334 px, shown in a 700 px window |
| `screens/panel/14d-verify-email.html` | 14d Verify email | Account created with email, not yet verified. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/14e-sign-in-failed.html` | 14e Sign-in failed | Google sign-in failed. | Sheet 256 px, shown in a 700 px window |
| `screens/panel/14e2-sign-in-cancelled.html` | 14e2 Sign-in cancelled | Variant of 14e: the Google window was closed. Only the act group changes. | 603 + 40 = 643 |
| `screens/panel/14f-sign-in-email.html` | 14f Sign in with email | Sign in chosen on 14c, or Use email on 25c. | Sheet 340 px, shown in a 700 px window |
| `screens/panel/14g-reset-password.html` | 14g Reset password | Forgot password chosen on 14f. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/14h-check-email.html` | 14h Check your email | Send link chosen on 14g. | Sheet 278 px, shown in a 700 px window |
| `screens/panel/15-vote-signed-in.html` | 15 Vote, signed in | Sample B on 13 Oct, before voting, keyboard focus on Real. | 603 + 40 = 643 |
| `screens/panel/16-voted.html` | 16 Voted | Sample B on 13 Oct, after voting Real. | 583 + 40 = 623 |
| `screens/panel/16d-how-this-score-was-built.html` | 16d How this score was built | Details behind 16: Sample B on 13 Oct, after voting. | 623 + 40 = 663 |
| `screens/panel/17-cant-vote.html` | 17 Can’t vote | Sample B on 13 Oct, too many votes. | 583 + 40 = 623 |
| `screens/panel/18-score-history.html` | 18 Score history | Sample B, opened from 13 a few minutes after the 14 Oct fact-check. | 490 + 40 = 530 |
| `screens/panel/19-account.html` | 19 Account | Signed in, opened from the menu. | 464 + 40 = 504 |
| `screens/panel/19b-delete-account.html` | 19b Delete account | Delete account tapped on the account page. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/19c-your-votes.html` | 19c Your votes | Opened from Your votes on 19, on 14 Oct: two posts from Needs votes, then Sample B, now 10 after its fact-check. | 508 + 40 = 548 |
| `screens/panel/19d-data-cleared.html` | 19d Data on this device cleared | Clear data on this device chosen on 19: the scores the panel kept on this computer are gone; still signed in. | 464 + 40 = 504 |
| `screens/panel/20-service-busy.html` | 20 Service busy | Pasted text kept after Check; the service is busy. | 340 + 40 = 380 |
| `screens/panel/20b-rate-limited.html` | 20b Rate-limited | Variant of 20: too many checks in a short time. | 340 + 40 = 380 |
| `screens/panel/25-menu-signed-out.html` | 25 Menu, signed out | Menu tapped on Sample B’s result on 13 Oct, signed out. | Sheet 321 px, shown in a 700 px window |
| `screens/panel/25b-menu-signed-in.html` | 25b Menu, signed in | Menu tapped on Sample B’s result on 13 Oct, signed in. | Sheet 349 px, shown in a 700 px window |
| `screens/panel/25c-sign-in-from-menu.html` | 25c Sign in from the menu | Sign in chosen on 25. Use email opens 14f. | Sheet 210 px, shown in a 700 px window |
| `screens/panel/25d-report-a-problem.html` | 25d Report a problem | Report a problem chosen in the Menu on 07: Sample A, with Sample Fact Desk’s fact-check. | Sheet 454 px, shown in a 700 px window |
| `screens/panel/25e-report-sent.html` | 25e Report sent | Send report chosen on 25d. | Sheet 158 px, shown in a 700 px window |

Website pages are responsive: one file each, with the wide layout from 720 px.

| File | Page | What it shows | Page height at 1280 / 390 px |
|---|---|---|---|
| `screens/web/21-home.html` | 21 Home | The home page, with the example result (Sample B on 13 Oct). | 922 / 1022 |
| `screens/web/21b-home-couldnt-read.html` | 21b Home, link not read | Check with a link that can’t be read: the link stays in the field, with the message under it. | 956 / 1078 |
| `screens/web/22-result.html` | 22 Result page, pasted text | A result for Sample B’s wording pasted on 13 Oct. | 680 / 833 |
| `screens/web/22b-not-checked.html` | 22b Not checked yet | A result link for a post with no result: never checked, or its record deleted. | 398 / 374 |
| `screens/web/23-how-it-works.html` | 23 How it works | How the score works, its limits, the record on Ethereum and your data. | 2727 / 3416 |
| `screens/web/24-needs-votes.html` | 24 Needs votes | Posts with few votes so far; signed in. | 627 / 897 |
| `screens/web/26-account.html` | 26 Account | Signed in, opened from the Account button in the header: your votes, sign out and delete account. | 852 / 1074 |
| `screens/web/26b-delete-account.html` | 26b Delete account | Delete account clicked on 26: the same question as 19b. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/27-sign-in.html` | 27 Sign in | Sign in clicked in the header, signed out: 25c’s choice, as a dialog over the page. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/27b-sign-in-email.html` | 27b Sign in with email | Use email chosen on 27: 14f’s sheet, as a dialog. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/28-new-password.html` | 28 Choose a new password | Opened from the link that 14h sends. | 484 / 460 |
| `screens/web/28b-password-saved.html` | 28b Password saved | Save password clicked on 28. | 372 / 374 |
| `screens/web/28c-link-expired.html` | 28c Link no longer works | The link from 14h opened after it expired or was used. | 444 / 374 |

At 360 px every default panel state fits 700 px, apart from the bottom padding of two: 05b (711 px), which
also carries the Checked anyway line, and 08 (720 px), which also carries a related fact-check. In both
the last line, the vote, ends inside the window, at 691 and 700 px; only the 20 px of padding under it is
below the fold. At 320 px, the narrowest side panel, these go over: 05b (729 px), 07d (738 px), 08 (778 px), 13 (705 px). 08 was accepted over 700 at
320 px in Pass 6; 07d is a details page, not a default state; in 13 the last line ends inside the window. In 14b at 320 px
the sheet covers the number but leaves the post visible.

Notes on particular files:

- 02 is an illustration: a simplified post on X with the context menu item, the toolbar icon in its four looks, and the
  panel opening into 03.
- 15 shows keyboard focus on Real with a `data-ct-demo-focus` attribute and a one-line style in that file only. In use,
  the same outline comes from `:focus-visible`.
- 14e2 is the 14e variant where the Google window was closed; only the act group changes.
- 20b is the 20 variant for too many checks in a short time.
- 05b is the result any post gets, with one line added under the heading.
- 14h doesn't say whether an account uses the email, so it can't be used to find out who has an account.
- 26b, 27 and 27b are drawn in a window, like a panel sheet: the dialog sits in the middle of a 1280 × 800 window and at
  the bottom of a 390 × 844 one, over the page.
- 28 is where the link from 14h lands. Its frames are as tall as the page, like 28b and 28c.
- 01b and 01c: the box is checked before anything is sent, so the API never gets an empty or oversized request
  (`invalid_request` shouldn't occur, table 4.5). What was pasted stays in the box. The website's home box shows the same two
  messages under it, as 21b does for a link it can't read.
- 04b: X didn't answer in time, which says nothing about the post. The link stays in the box, so Check tries again. On the
  website the home box says the same under the link.
- 09b: the score came back before its reasons. The panel asks again every 2 seconds for up to 30; the line is a
  `role="status"` region, so the rows are announced when they arrive. After 60 seconds without them, it shows 09c. There
  is no helpful question until there is an explanation.
- 10b: before you vote, Voters says why its weight is low, divided, and not by how much (FR-VT-5). The details page would say
  “Low weight: the votes so far are divided.”
- 12b: the search for fact-checks failed or timed out, so the post is marked not searched and searched again the next day
  (UC-01 7b, UC-09). Its details page would read “Not searched yet. Searched again on 14 Oct 2026.”
- 19 and 19d: each action does what its name says (4.1.6). Sign out clears the sign-in on this device. Clear data on this
  device forgets the scores the panel keeps on this computer for the Changed from line (13), and leaves you signed in.
  Delete account deletes the account (19b). 19d says Clear data is done where its button was.
- 25d and 25e: Report a problem from the Menu, drawn over 07. The fact-check choice shows only when the result shows a
  fact-check, applied or related. Reports go to the team (UC-14) and never change a score. On the website, Report a
  problem sits under Check another post on the result page (22) and opens the same sheet as a dialog.
- 22b: a result link with no result behind it, because the post was never checked or its record was deleted at the
  author's request (UC-12). Check this post starts a new check.

## Screens by use case

The screens in the order of the use cases in the system design (table 3.12), UC-01 to UC-16. Each screen is listed once,
where it first comes up.

**UC-01 Check a post.** Right-click a post on X and choose Check with CrowdTrust (02): the panel opens on 03, checking,
then 06 from about 3 seconds, then the result, 09 (Sample B on 12 Oct: 48, Uncertain, no votes yet). The reasons can
arrive after the score (09b), or not at all (09c). The toolbar icon with no post open gives 01, the paste box; Check with
nothing in it gives 01b, with over 5,000 characters 01c. A private or deleted post gives 04, and 04b when X didn't respond;
in both the text can be pasted instead. When CrowdTrust is busy (20) or too many checks were made (20b), the text stays in
the box with Try again. Fact-checks: 12, none yet, rechecked daily; 12b, not searched yet; 08, a fact-check of a different
claim that doesn't change the score; 07, a fact-check applies (Sample A, “False”, 10); 13, the score changed since the
reader last looked (Sample B on 14 Oct, from 51 to 10). Check another post is the + in the post header, and the first
item in the Menu. On the website the home (21) does the same: Check gives the result page (22), or 21b when a link can't
be read; a result link with no result gives 22b.

**UC-02 Check anyway.** 05 says a post makes no checkable claim; Check anyway gives 05b, a normal result marked
“Checked anyway.”

**UC-03 Check pasted text.** The result for pasted text, 11, has no Author's record row. On the website, 22.

**UC-04 See how the score was built.** Every result has the Trust Index, its band, the band's definition and What moved it
from 50, and ends with Was this explanation helpful? (FR-CL-7). How this score was built opens the details: 16d, 07d and
11d. How it works (23) explains the number, the bands, the evidence and its limits.

**UC-05 See the score history.** Score history (18) lists every change, newest first, with its cause.

**UC-06 Sign in or sign up.** Voting signed out (14) opens Sign in to vote: Continue with Google or Use email. A first
sign-up shows the privacy notice (14b); with email, 14c makes the account and 14d asks to verify it. Google can fail (14e)
or be cancelled (14e2). An account made with email signs in on 14f; Forgot password opens 14g, then 14h, and the link in
the email opens 28 on the website, then 28b, or 28c when the link is old. From the Menu (25), Sign in opens 25c. On the
website, Sign in in the header opens 27, then 27b.

**UC-07 Vote.** 10 shows voters at medium weight before you vote, 10b voters divided. Signed in: 15, about to vote
(keyboard focus on Real); 16, voted, with the vote's weight; 16d, the details. 17: too many votes, try again later. On the
website, Needs votes (24) lists posts with few votes, fewest first; Vote opens that post's result page, laid out as 22.

**UC-08 Manage the account.** The Menu, signed in (25b), opens Account (19): Your votes (19c), where a row opens that
post's result (Sample B's opens 13); How your vote is weighted, which opens How it works at Three kinds of evidence, in a
new tab; Sign out, with a note for shared computers; Clear data on this device (19d when done); Delete account (19b). On
the website, signed in, the Account button opens 26, where Delete account opens 26b.

**UC-09 Recheck fact-checks daily.** No screen of its own: its results show as Rechecked daily (12), Trying again tomorrow
(12b) and the change in 13.

**UC-10 Record scores on Ethereum.** Score history (18) marks each change On chain, with View record on Sepolia Etherscan,
or Pending; the details screens end “Recorded on Ethereum on …”.

**UC-11 Deploy a model update** and **UC-12 Delete an author's record** are for administrators and have no screens. After
UC-12 a post's old result link gives 22b.

**UC-13 Check the record on chain.** View record (18, 07d, 11d, 16d) opens the transaction on Sepolia Etherscan in a new
tab; How it works (23) explains what is recorded and how to compare it.

**UC-14 Monitor the service.** For administrators; Report a problem (25d, 25e, and 22 on the website) feeds it with wrong
fact-check matches and broken links (FR-CL-8).

**UC-15 Delete data when it expires** and **UC-16 Run the crowd simulation** have no screens; the privacy notice (14b) and
How it works (23) say IP addresses are kept for 30 days.

Not designed yet: the page that 14d's verification link opens; the website's own drawings of 14b to 14d, 14g, 14h, 25d
and 25e, which are the panel's sheets shown as dialogs; the details pages of 09b, 09c, 10b and 12b; the privacy policy;
and the results of the other sample posts that the rows of Your votes and the Vote links open.

## Sample data

Everything on the screens is sample data and should be replaced with live data: handles, post text, dates, scores, the
values and weights in What moved it from 50, voter shares, the fact-check publisher (Sample Fact Desk), claims and
ratings, the email address `sample.reader@example.com`, the Sepolia Etherscan link (a made-up transaction), the chart on
How it works (marked there as illustrative until the test results are in), the posts listed on Needs votes and the
reader's votes in Your votes.

### One post, one timeline

Sample B is the city-buses post: “From next month all city buses will be free on weekends, the council confirmed today.”
by `@sample_city_news`, posted on 12 Oct 2026.

| Date | What happens | Trust Index | Screens |
|---|---|---|---|
| 12 Oct 2026 | First checked, no votes yet | 48 | 02, 03, 06, 09 (and 09b, 09c: its reasons late, or unavailable); history entry “First checked”, on chain |
| 13 Oct 2026 | Votes arrive: Voters +3 at 7% weight. The reader signs up and votes Real. | 51 | 08, 12 (and 12b, when the search for fact-checks timed out), 14 to 17 with 14b to 14h, 16d (recorded on Ethereum on 13 Oct 2026), the menu (25 to 25c), home example (21, 21b, 27, 27b), Needs votes (24); history entry “Voters”, on chain |
| 14 Oct 2026 | Sample Fact Desk rates it “False” | 10 | 13, 18 (the history entry is Pending, because fact-check changes are recorded within about 15 minutes); Your votes (19c, 26, 26b) |

Fact-checks are looked up daily for 30 days after the first check, so 16d reads “Rechecked daily until 11 Nov 2026.”
Only 13, 18 and Your votes come after the fact-check on 14 Oct; every other state is dated 12 or 13 Oct.

### The other samples

| Sample | Post | Story | Screens |
|---|---|---|---|
| A | `@sample_health_tips`, 12 Oct 2026: “Drinking warm lemon water every morning cures type 2 diabetes. Doctors won’t tell you this.” | First checked 12 Oct: model score 24, voters −3, so 21. The daily recheck on 13 Oct matched Sample Fact Desk’s 28 Sep 2026 rating “False”, so 10. Recorded on Ethereum on 13 Oct 2026. | 07, 07d; Report a problem over it (25d, 25e) |
| Pasted text | Sample B’s wording, pasted from a chat on 13 Oct 2026 | 54: Post text +4, no votes yet, no author to score. Recorded on 13 Oct 2026; rechecked daily until 12 Nov 2026. | 11, 11d, 22 |
| D | `@sample_ferry_news`, 13 Oct 2026: “The harbour ferry will run every 15 minutes from Monday, the operator says.” | 57: Author’s record +3, Post text −2, voters at medium weight (shown after you vote). Earlier that day, while its voters were divided, 51 (10b). Its own post, so B’s timeline stays whole. Its link, pasted while X wasn’t responding, gives 04b. | 10, 10b, 04b |
| C | `@sample_reader`, 13 Oct 2026: a personal update | No checkable claim, so no score (05). After Check anyway: 52, Author’s record 0, Post text +2, no votes yet (05b). | 05, 05b |

The related fact-check in 08 (Sample Fact Desk, 3 Oct 2026, “Mostly false”, about free buses for students) is about a
different claim and doesn't change the score. The website's Needs votes list adds three more sample posts (44, 62, 38).
The article pasted in 01c is a made-up council story about Sample B's claim, 5,196 characters long.

Your votes (19c, 26, 26b) is seen after the fact-check. The reader signed up on 13 Oct to vote Real on Sample B, and on
14 Oct voted on two posts that Needs votes listed on 13 Oct: Real on `@sample_weather_desk` (44) and Fake on
`@sample_transit_watch` (62). Newest first, so Sample B, now 10 and Fake, comes last.

### Rules the samples follow

- Bands: Fake 0 to 29, Uncertain 30 to 69, Real 70 to 100.
- The line under the number, without a fact-check: the band's definition, as How it works gives it. While no one has
  voted, a muted line follows: how often posts scored near that number turned out true, rounded to the nearest 10
  (“About half” near 50). The words for the score without a fact-check stay as they were: Very likely false (0 to 14),
  Likely false (15 to 29), Leans false (30 to 44), Evenly balanced (45 to 55), Leans true (56 to 69), Likely true (70 to
  84), Very likely true (85 to 100), as in “Without the fact-check, it would be 51 (Evenly balanced).”
- What moved it from 50: at most three rows on one zero line, 4 px per point, scaled down when a value is above 10 so the
  longest bar is 40 px. Before you vote, Voters shows only its weight level, or divided when its votes disagree.
- A fact-check sets the score, and a “False” rating gives 10 (decision D4); the score without it stays in the details.
  Once a fact-check applies, voting is closed.

## Motion

Only two things move: the marker on a new result, and the progress bar while a post is checked. Nothing else animates.

**Marker glide** (`CT.glide`, runs on page load for every `.ct-strip[data-ct-score]`)

- Starts at 50 and ends on the score in 600 ms (`--ct-glide-duration`).
- 0 to 72% of the time (`--ct-glide-peak`): from 50 to 2 points past the score, away from 50 (`--ct-glide-overshoot`),
  easing `cubic-bezier(.25, .7, .35, 1)` (`--ct-ease-glide-out`).
- 72 to 100%: back to the score, `ease-in-out` (`--ct-ease-glide-back`).
- Measured in state 16 (score 51): 50 at 0 ms, 52.8 at 240 ms, 53 at 432 ms, 51 at 600 ms.
- The marker's resting place is CSS (`left` from `--ct-score`, clamped to the strip), so it is right without JavaScript.
- Runs when a new result renders, not on scroll or when the panel regains focus.

**Progress bar** (`CT.progress`)

- Fills with elapsed time over the typical 10 s (`--ct-progress-typical`), and holds at 90% (`--ct-progress-cap`) until
  `finish()` fills it.
- After 3 s the hint reads “Usually about 10 seconds” (`--ct-progress-hint-after`). After 20 s it reads “Taking longer than
  usual” and Cancel appears (`--ct-progress-slow-after`). No steps, no spinner.
- 03 is drawn at 1 s, 06 at 4 s. `components.html` has a live bar and the 20 s state.

**Reduced motion** (`prefers-reduced-motion: reduce`): the marker is placed on the score at once, and the bar updates
once a second instead of every frame.

`js/ct.js` keeps its own copy of these numbers (`GLIDE` and `PROGRESS` at the top); keep them in step with `tokens.css`.

## Accessibility

- Language is `en-GB`. Each panel screen has one `h1`: the verdict heading on a result, the message title on a message,
  the page title under an app bar, and “New check” when no post is open.
- The verdict reads as one heading, for example “Trust Index 51 out of 100: Uncertain” (visually hidden). The number row and
  the strip are `aria-hidden`, so nothing is read twice. The band is always a word next to its glyph, never colour alone.
  In 05b the Checked anyway line comes right after the heading, so it is read with the score.
- Bars in What moved it from 50 are `aria-hidden`; the values are text. In Score history the arrow is hidden and each
  change reads “From 51 to 10”. In Your votes each score reads “Trust Index 10 out of 100”.
- Labels: every button and link has a name. Icon buttons carry `aria-label` (New check, Menu, Back, Close, Account). Fields
  have visible labels. The paste box has a visually hidden label that reads the same as its placeholder, “Paste a link to
  a post, or the text itself”, so the name matches what you see; in 04 the visible “Paste the text instead” is its label.
  Hints are tied to their field with `aria-describedby`. Alerts use `role="alert"`. Decorative icons are `aria-hidden`;
  meaning is always in the text beside them.
- In 21b the field has `aria-invalid="true"` and `aria-describedby` pointing at the message, which is `role="alert"`, so it
  is read when it appears and again when the field has focus. The link stays in the field, so it can be fixed.
- Sign-in fields use `autocomplete`: `email` and `current-password` in 14f and 27b, `new-password` in 14c and 28, so browsers
  and password managers fill them. 28 also carries the account's email as a hidden `autocomplete="username"` field, so a
  password manager saves the new password against it.
- Each row in Your votes is one link, named by the handle and the post text; the vote and the score follow as text. The
  whole row is the target, and the focus outline goes round the row.
- Links are underlined. View record opens Sepolia Etherscan in a new tab and says so to screen readers, and so do the
  panel's links to the website (How it works, Privacy and How your vote is weighted).
- Focus: a 2 px ink outline, 2 px away, on `:focus-visible` (state 15 shows it). Icon buttons are at least 36 px, buttons
  40 px, full-width and website buttons 44 px, and menu rows 48 px. Text links are smaller; each one passes the spacing
  test of WCAG 2.5.8 (a 24 px circle on it meets no other target), checked on every screen.
- Contrast: all text is at least 4.5:1. The lowest is 5.49:1 (muted labels on the quiet strip zones). White on the
  current band zone is 6.57 (Fake), 6.06 (Uncertain) and 5.41 (Real). Muted text is never used on yellow.
- Sheets are `role="dialog"` with `aria-modal="true"`, named by their title. When one opens, move focus into it, keep focus
  inside, close it with Escape and return focus to the control that opened it. The scrim is `aria-hidden`. A native
  `<dialog>` opened with `showModal()` gives you this; keep the `ct-sheet` class on it, reset its default margin, border and
  maximum width, and style `::backdrop` like `.ct-scrim`. Sheets are fixed to the side panel's viewport, so a sheet opens
  in view even when the result is scrolled, and a sheet taller than the window scrolls inside itself. On the website,
  Delete account (26b) and Sign in (27, 27b) work the same way.
- The menu is a sheet named Menu with a list of links. The Menu button has `aria-haspopup="dialog"` and `aria-expanded`,
  `"true"` while the menu is open (25, 25b). In 26 the Account button in the header has `aria-current="page"`.
- Progress: the bar is `role="progressbar"` with `aria-valuenow`. The hint is a `role="status"` region that stays in the
  page while empty, so screen readers announce it once when it appears and once when it changes. `ct.js` only touches the
  page when a value changes.
- Reduced motion is honoured as above.
- Dates are `<time datetime>`. The post text is clamped to two lines in the panel but stays whole in the page, so screen
  readers read all of it. The same goes for the rows of Needs votes and Your votes.
- Website: the chart is an image with a text alternative and a visually hidden data table. Each Vote button on Needs votes
  says which post it is for.

## Decisions, Passes 5 to 7.5

**Pass 5: one focal point**

- The Trust Index number is the one focal point. Everything else is quieter.
- A result has three groups, 24 px apart: the verdict (label, number, band, one line, the strip), why (What moved it from
  50, at most three rows on one zero line, and the links), and act (status lines and the vote, under a full-width divider).
- Each default state fits a 700 px window at 360 px, including Chrome's header.

**Pass 6: its own look** (the trial, approved as the baseline)

- Cool neutrals; band colours only for the verdict; yellow only on the mark, the website hero and primary buttons.
- Fira Sans only. The number in 500 at 56 px; quoted ratings in 700 with curly quotes.
- Material Symbols Rounded at 20 px: filled for status, weight 500 outlines for actions.
- 8 px corners, 4 px strip ends. Tonal vote buttons: quiet fill, no border, 40 px.
- The ruler edge under the post header is the one brand device in the panel: a short tick every 8 px, a long one every
  40 px, the long ticks on the 16 px gutter. The website has no ruler.
- Copy: sentence case, no “we”, numerals, no middle dots or spaced dashes, no chevrons or arrows on links. Labels “Trust
  Index” and “What moved it from 50”; calibration lines under the number.
- Settled: before voting, Voters shows only its weight level, and the small leak in the net is accepted (FR-VT-5). Only the
  marker moves.
- Not used: warm earthy tones, serif type, thin outline icons, caps or letter-spacing, step checklists, soft shadows,
  gradients, labels that add nothing.

**Pass 7: rollout and the Ethereum record**

- Status lines in one weight: icon first, the key words in ink, the rest muted. The band strip is 18 px.
- Every state rolled out: panel 01 to 20 with 14b to 14e and 19b, the details screens 07d, 11d and 16d, and website pages
  21 to 24.
- The record on Ethereum (Sepolia, the test network): each post's Trust Index, what changed it and when, plus a daily
  fingerprint (hash) of the whole history. New scores and fact-check changes are recorded within about 15 minutes, votes
  once a day. No personal data: no author handles, author records, votes or voter details.
- Every Score history entry shows On chain with View record, or Pending. Votes appear as one entry per day, with no counts.
  Details screens end with “Recorded on Ethereum on …” and View record. How it works explains the record.
- The link icon only; nothing suggests the record shows a post is true.

**Pass 7.1: three fixes**

- 19b: Delete account is solid ink with white text; Cancel stays tonal. Yellow is never a destructive action.
- One timeline for the city-buses post, as above, and 16d ends “Recorded on Ethereum on 13 Oct 2026.”
- The privacy notice (14b) and Your data on How it works list what is kept: the email address; the name and profile photo
  that Google provides, for people who sign in with Google; votes; IP addresses, for 30 days, to limit abuse.

**Pass 7.3: D4, the record, the home field**

- Pass 7.1's look and its home (the yellow band, the paste card, the Example result with Try this example) are the final
  design.
- Decision D4: a fact-check rated “False” gives a Trust Index of 10.
- The record on Ethereum also keeps each post's machine score and its Real and Fake vote counts; votes only as totals
  (D6, FR-HS-6, NFR-PR-6).
- The home field's accessible name matches its placeholder (WCAG 2.5.3).

**Pass 7.4: eight gaps**

- The menu is a sheet of links (G18), with a Sign in sheet of its own (25c). Signing in with email has its sheet (G12).
- Your votes is a list in the panel (G4) and on the website's account page (G8), built from the Needs votes rows.
- Checked anyway is marked with one info line, not a different result (G17).
- On the website a link that can't be read keeps the link in the field, with the message under it (G13).
- A related fact-check's claim is its link, so 08 keeps its height (G7). How your vote is weighted opens How it works at
  Three kinds of evidence.
- On the website, from 720 px, a sheet is a dialog in the middle of the window.

**Pass 7.5: the open items**

- Forgot password: the link is asked for in the panel (14g, 14h) and the new password chosen on the website (28 to 28c).
  The sheet doesn't say whether an account uses the email.
- The website's Sign in opens the panel's sign-in sheets, as dialogs (27, 27b).
- Rows that are links (the menu, Your votes) carry no underline at rest; the whole row is the target. Links in running
  text stay underlined.
- A handle and the text after it are separated by a space, not a margin.
- Every field is named by what you see (the paste box). No page scrolls sideways, down to 320 px.

## Differences from the Pass 7 renders

Apart from the three fixes, the panel screens match the approved Pass 7 renders pixel for pixel at 360 px, and website text
sits within a pixel of them. These differ on purpose:

- States with a sheet are shown in a 700 px window, with the sheet at the bottom, because sheets are now fixed to the side
  panel's viewport. Pass 7 drew them over the content only.
- On the result page, Check another post lines up with the status text above it. It was indented 10 px.
- Sheet text never leaves one word on its last line (19b's first paragraph), and “fact-checks” doesn't break at its hyphen.
- 02 draws Chrome's side panel header on the panel, as the gallery does.
- 14e2 is a whole screen. Pass 7 showed only its act group.
- To keep 13 and 18 the only screens after a fact-check date, Sample A is now posted on 12 Oct with its recheck on 13 Oct
  (07, 07d), Sample C is dated 13 Oct (05), and state 10 uses Sample D.

## Assets and licences

- Fira Sans, SIL Open Font License 1.1 (`licenses/FiraSans-OFL.txt`). The woff2 files are Fira Sans 4.203 from
  @fontsource/fira-sans 5.3.0: latin and latin-ext subsets, weights 400, 500 and 700.
- Material Symbols Rounded, Apache License 2.0 (`licenses/MaterialSymbols-Apache-2.0.txt`). The names, forms and uses are
  listed in `assets/icons/material-symbols-used.md`. The SVGs were drawn from the variable font at weight 500, grade 0,
  optical size 24 (the font's own SVG downloads are drawn at optical size 48 and look thin at 20 px). Passes 7.4 and 7.5
  use no new icons.
- Logo: `crowdtrust-mark.svg` (the mark in ink), `crowdtrust-app-icon.svg` (the mark on the yellow tile),
  `crowdtrust-app-icon-16.svg` (a simpler drawing for 16 px and below) and `crowdtrust-lockup.svg` (app icon and wordmark;
  the wordmark is outlined from Fira Sans Bold, so it needs no font).

## How it was checked

- Every screen rendered in Chromium: panel states at 360 and 320 px, website pages at 1280 and 390 px. Checked for height,
  sideways overflow, cut-off text, fonts loaded, console errors and failed requests. None found.
- The Do not use list swept on every screen, along with yellow outside its three uses and “we” in copy. Nothing found.
- Text contrast measured on every text run, and the accessibility basics above checked on every screen and on
  `components.html` and `index.html`.
- The new and changed screens were also checked for focus order, each dialog named and modal, the paste box's name, the
  Your votes row links (a click anywhere on a row opens it), one `main` per page and the copy rules. Every website page,
  at 1280, 390, 360 and 320 px, has no sideways scroll. Every link to another screen file, and to a place in one
  (`#evidence`), resolves. Every target under 24 px, on every screen, was put through the WCAG 2.5.8 spacing test.
- Motion sampled with the Web Animations API, with and without reduced motion; the progress hint and Cancel checked at 3 s
  and 20 s.
- Each Pass 7.4 screen compared with its Pass 7.4 render: identical, apart from 14f (the Forgot password line) and the
  rows of 19c, 24, 26 and 26b (the space after the handle). 01, 04, 20, 20b and 21 to 23 look exactly as before.
  `components.html` and `index.html` change by the pass number and the new parts and screens, and `index.html` by its
  390 px frames. Every new screen was looked at on its own, at 360 and 320 px, or at 1280, 390 and 360 px.

## Motion

Only two things move: the marker on a new result, and the progress bar while a post is checked. Nothing else animates;
a tooltip appears after the pointer has rested for 400 ms (`--ct-tip-delay`), and at once on keyboard focus, without
moving or fading.

**Marker glide** (`CT.glide`, runs on page load for every `.ct-strip[data-ct-score]`)

- Starts at 50 and ends on the score in 600 ms (`--ct-glide-duration`).
- 0 to 72% of the time (`--ct-glide-peak`): from 50 to 2 points past the score, away from 50 (`--ct-glide-overshoot`),
  easing `cubic-bezier(.25, .7, .35, 1)` (`--ct-ease-glide-out`).
- 72 to 100%: back to the score, `ease-in-out` (`--ct-ease-glide-back`).
- Measured in state 16 (score 51): 50 at 0 ms, 52.8 at 240 ms, 53 at 432 ms, 51 at 600 ms.
- The marker's resting place is CSS (`left` from `--ct-score`, clamped to the strip), so it is right without JavaScript.
- Runs when a new result renders, not on scroll or when the panel regains focus.

**Progress bar** (`CT.progress`)

- Fills with elapsed time over the typical 10 s (`--ct-progress-typical`), and holds at 90% (`--ct-progress-cap`) until
  `finish()` fills it.
- After 3 s the hint reads “Usually about 10 seconds” (`--ct-progress-hint-after`). After 20 s it reads “Taking longer than
  usual” and Cancel appears (`--ct-progress-slow-after`). No steps, no spinner.
- 03 is drawn at 1 s, 06 at 4 s. `components.html` has a live bar and the 20 s state.

**Reduced motion** (`prefers-reduced-motion: reduce`): the marker is placed on the score at once, and the bar updates
once a second instead of every frame.

`js/ct.js` keeps its own copy of these numbers (`GLIDE` and `PROGRESS` at the top); keep them in step with `tokens.css`.

## Accessibility

- Language is `en-GB`. Each panel screen has one `h1`: the verdict heading on a result, the message title on a message,
  the page title under an app bar, and “New check” when no post is open.
- The verdict reads as one heading, for example “Trust Index 51 out of 100: Uncertain” (visually hidden). The number row and
  the strip are `aria-hidden`, so nothing is read twice. The band is always a word next to its glyph, never colour alone.
  In 05b the Checked anyway line comes right after the heading, so it is read with the score.
- Bars in What moved it from 50 are `aria-hidden`; the values are text. In Score history the arrow is hidden and each
  change reads “From 51 to 10”. In Your votes each score reads “Trust Index 10 out of 100”.
- Labels: every button and link has a name. Icon buttons carry `aria-label` (Check another post, Menu, Back, Close,
  Helpful, Not helpful, Account), and show the same words in a tooltip on hover and keyboard focus. The tooltip can be
  hidden with Escape without moving the pointer or focus, the pointer can move onto it, and it stays until the pointer or
  focus leaves (WCAG 2.2, 1.4.13). Fields have visible labels. The paste box has a visually hidden label that reads the
  same as its placeholder, “Paste a link to a post, or the text itself”, so the name matches what you see; in 04 and 04b
  the visible “Paste the text instead” is its label. Hints are tied to their field with `aria-describedby`. Alerts use
  `role="alert"`. Decorative icons are `aria-hidden`; meaning is always in the text beside them.
- In 21b, 01b and 01c the field has `aria-invalid="true"` and `aria-describedby` pointing at the message, which is
  `role="alert"`, so it is read when it appears and again when the field has focus. What was in the field stays, so it can
  be fixed.
- Was this explanation helpful? is a group named by the question; its two buttons are toggle buttons (`aria-pressed`).
- Report a problem (25d) is a fieldset named by its question; each choice is a radio button as large as its 44 px row,
  tied to its label. The round mark is drawn, and keyboard focus outlines it.
- Sign-in fields use `autocomplete`: `email` and `current-password` in 14f and 27b, `new-password` in 14c and 28, so browsers
  and password managers fill them. 28 also carries the account's email as a hidden `autocomplete="username"` field, so a
  password manager saves the new password against it.
- Each row in Your votes is one link, named by the handle and the post text; the vote and the score follow as text. The
  whole row is the target, and the focus outline goes round the row.
- Links are underlined. View record opens Sepolia Etherscan in a new tab and says so to screen readers, and so do the
  panel's links to the website (How it works, Privacy and How your vote is weighted).
- Focus: a 2 px ink outline, 2 px away, on `:focus-visible` (state 15 shows it). Icon buttons are at least 36 px (the thumbs
  28 px), buttons 40 px, full-width and website buttons 44 px, choices 44 px and menu rows 48 px. Text links are smaller;
  each one passes the spacing test of WCAG 2.5.8 (a 24 px circle on it meets no other target), checked on every screen.
- Contrast: all text is at least 4.5:1. The lowest is 5.49:1 (muted labels on the quiet strip zones). White on the
  current band zone is 6.57 (Fake), 6.06 (Uncertain) and 5.41 (Real). Muted text is never used on yellow. Tooltips are
  white on ink, 17.8:1.
- Sheets are `role="dialog"` with `aria-modal="true"`, named by their title. When one opens, move focus into it, keep focus
  inside, close it with Escape and return focus to the control that opened it. The scrim is `aria-hidden`. A native
  `<dialog>` opened with `showModal()` gives you this; keep the `ct-sheet` class on it, reset its default margin, border and
  maximum width, and style `::backdrop` like `.ct-scrim`. Sheets are fixed to the side panel's viewport, so a sheet opens
  in view even when the result is scrolled, and a sheet taller than the window scrolls inside itself. On the website,
  Delete account (26b) and Sign in (27, 27b) work the same way.
- The menu is a sheet named Menu with a list of links. The Menu button has `aria-haspopup="dialog"` and `aria-expanded`,
  `"true"` while the menu is open (25, 25b). In 26 the Account button in the header has `aria-current="page"`.
- Progress: the bar is `role="progressbar"` with `aria-valuenow`. The hint is a `role="status"` region that stays in the
  page while empty, so screen readers announce it once when it appears and once when it changes. `ct.js` only touches the
  page when a value changes. 09b's line and 19d's are `role="status"` too.
- Reduced motion is honoured as above.
- Dates are `<time datetime>`. The post text is clamped to two lines in the panel but stays whole in the page, so screen
  readers read all of it. The same goes for the rows of Needs votes and Your votes.
- Website: the chart is an image with a text alternative and a visually hidden data table. Each Vote button on Needs votes
  says which post it is for.

## Decisions, Passes 5 to 7.6

**Pass 5: one focal point**

- The Trust Index number is the one focal point. Everything else is quieter.
- A result has three groups, 24 px apart: the verdict (label, number, band, one line, the strip), why (What moved it from
  50, at most three rows on one zero line, and the links), and act (status lines and the vote, under a full-width divider).
- Each default state fits a 700 px window at 360 px, including Chrome's header.

**Pass 6: its own look** (the trial, approved as the baseline)

- Cool neutrals; band colours only for the verdict; yellow only on the mark, the website hero and primary buttons.
- Fira Sans only. The number in 500 at 56 px; quoted ratings in 700 with curly quotes.
- Material Symbols Rounded at 20 px: filled for status, weight 500 outlines for actions.
- 8 px corners, 4 px strip ends. Tonal vote buttons: quiet fill, no border, 40 px.
- The ruler edge under the post header is the one brand device in the panel: a short tick every 8 px, a long one every
  40 px, the long ticks on the 16 px gutter. The website has no ruler.
- Copy: sentence case, no “we”, numerals, no middle dots or spaced dashes, no chevrons or arrows on links. Labels “Trust
  Index” and “What moved it from 50”; calibration lines under the number.
- Settled: before voting, Voters shows only its weight level, and the small leak in the net is accepted (FR-VT-5). Only the
  marker moves.
- Not used: warm earthy tones, serif type, thin outline icons, caps or letter-spacing, step checklists, soft shadows,
  gradients, labels that add nothing.

**Pass 7: rollout and the Ethereum record**

- Status lines in one weight: icon first, the key words in ink, the rest muted. The band strip is 18 px.
- Every state rolled out: panel 01 to 20 with 14b to 14e and 19b, the details screens 07d, 11d and 16d, and website pages
  21 to 24.
- The record on Ethereum (Sepolia, the test network): each post's Trust Index, what changed it and when, plus a daily
  fingerprint (hash) of the whole history. New scores and fact-check changes are recorded within about 15 minutes, votes
  once a day. No personal data: no author handles, author records, votes or voter details.
- Every Score history entry shows On chain with View record, or Pending. Votes appear as one entry per day, with no counts.
  Details screens end with “Recorded on Ethereum on …” and View record. How it works explains the record.
- The link icon only; nothing suggests the record shows a post is true.

**Pass 7.1: three fixes**

- 19b: Delete account is solid ink with white text; Cancel stays tonal. Yellow is never a destructive action.
- One timeline for the city-buses post, as above, and 16d ends “Recorded on Ethereum on 13 Oct 2026.”
- The privacy notice (14b) and Your data on How it works list what is kept: the email address; the name and profile photo
  that Google provides, for people who sign in with Google; votes; IP addresses, for 30 days, to limit abuse.

**Pass 7.3: D4, the record, the home field**

- Pass 7.1's look and its home (the yellow band, the paste card, the Example result with Try this example) are the final
  design.
- Decision D4: a fact-check rated “False” gives a Trust Index of 10.
- The record on Ethereum also keeps each post's machine score and its Real and Fake vote counts; votes only as totals
  (D6, FR-HS-6, NFR-PR-6).
- The home field's accessible name matches its placeholder (WCAG 2.5.3).

**Pass 7.4: eight gaps**

- The menu is a sheet of links (G18), with a Sign in sheet of its own (25c). Signing in with email has its sheet (G12).
- Your votes is a list in the panel (G4) and on the website's account page (G8), built from the Needs votes rows.
- Checked anyway is marked with one info line, not a different result (G17).
- On the website a link that can't be read keeps the link in the field, with the message under it (G13).
- A related fact-check's claim is its link, so 08 keeps its height (G7). How your vote is weighted opens How it works at
  Three kinds of evidence.
- On the website, from 720 px, a sheet is a dialog in the middle of the window.

**Pass 7.5: the open items**

- Forgot password: the link is asked for in the panel (14g, 14h) and the new password chosen on the website (28 to 28c).
  The sheet doesn't say whether an account uses the email.
- The website's Sign in opens the panel's sign-in sheets, as dialogs (27, 27b).
- Rows that are links (the menu, Your votes) carry no underline at rest; the whole row is the target. Links in running
  text stay underlined.
- A handle and the text after it are separated by a space, not a margin.
- Every field is named by what you see (the paste box). No page scrolls sideways, down to 320 px.

**Pass 7.6: less noise, nothing lost** (trials A to C on 09, 16, 13 and 07, then every screen)

- Trial A, plain language, was set aside: “Not sure yet” read as a let-down from a fact-checking tool, and dropping where
  the score came from went against the requirements. Trial B kept every requirement on the first screen and added
  FR-CL-7; trial C took away the noise that came with it.
- Every requirement stays on the first screen. Quieter means fewer rows, fewer filled shapes and nothing said twice: one
  header row, two thumb buttons in place of two tonal ones, muted bars. Trial C has as many filled shapes as Pass 7.5 with
  more on the screen.
- The overflow menu holds the actions used less often (Cloudscape's inline actions guidance), Report among them, as in X's
  Community Notes; icon buttons name themselves on hover and focus, as Cloudscape's do.
- The line under a score is the band's definition; the calibration note only while no one has voted. Uncertain is a normal
  result, not a warning.
- The helpful question rates the explanation, never the result: it sits under the explanation and has no effect on any
  score (4.1.6).
- Not taken: folding the reasons away behind a link (NewsGuard's badge, then summary, then label), because the reasons
  belong on the first screen; and bands of impact in place of points (Borrowell), because FR-MS-5 wants the points.

## Differences from the Pass 7 renders

Up to Pass 7.5 the panel screens matched the approved Pass 7 renders pixel for pixel at 360 px, apart from the fixes. Pass
7.6 changes every result on purpose, as above. These differences date from Pass 7.1:

- States with a sheet are shown in a 700 px window, with the sheet at the bottom, because sheets are now fixed to the side
  panel's viewport. Pass 7 drew them over the content only.
- On the result page, Check another post lines up with the status text above it. It was indented 10 px.
- Sheet text never leaves one word on its last line (19b's first paragraph), and “fact-checks” doesn't break at its hyphen.
- 02 draws Chrome's side panel header on the panel, as the gallery does.
- 14e2 is a whole screen. Pass 7 showed only its act group.
- To keep 13 and 18 the only screens after a fact-check date, Sample A is now posted on 12 Oct with its recheck on 13 Oct
  (07, 07d), Sample C is dated 13 Oct (05), and state 10 uses Sample D.

## Assets and licences

- Fira Sans, SIL Open Font License 1.1 (`licenses/FiraSans-OFL.txt`). The woff2 files are Fira Sans 4.203 from
  @fontsource/fira-sans 5.3.0: latin and latin-ext subsets, weights 400, 500 and 700.
- Material Symbols Rounded, Apache License 2.0 (`licenses/MaterialSymbols-Apache-2.0.txt`). The names, forms and uses are
  listed in `assets/icons/material-symbols-used.md`. The SVGs were drawn from the variable font at weight 500, grade 0,
  optical size 24 (the font's own SVG downloads are drawn at optical size 48 and look thin at 20 px). Pass 7.6 adds
  `thumb_up` (outlined, and filled once chosen), `thumb_down` and `flag`.
- Logo: `crowdtrust-mark.svg` (the mark in ink), `crowdtrust-app-icon.svg` (the mark on the yellow tile),
  `crowdtrust-app-icon-16.svg` (a simpler drawing for 16 px and below) and `crowdtrust-lockup.svg` (app icon and wordmark;
  the wordmark is outlined from Fira Sans Bold, so it needs no font).

## How it was checked

- Every screen rendered in Chromium: panel states at 360 and 320 px, website pages at 1280 and 390 px. Checked for height,
  sideways overflow, cut-off text, fonts loaded, console errors and failed requests. None found.
- The Do not use list swept on every screen, along with yellow outside its three uses and “we” in copy. Nothing found.
- Text contrast measured on every text run, and the accessibility basics above checked on every screen and on
  `components.html` and `index.html`.
- Every screen was also checked for the copy rules, sideways scroll (every website page at 1280, 390, 360 and 320 px) and
  each dialog named and modal. Every link to another screen file, and to a place in one, resolves. Every target under
  24 px, on every screen, was put through the WCAG 2.5.8 spacing test.
- Pass 7.6: every icon button names itself in its tooltip, on every screen. Each one a pointer can reach (not under a
  sheet's scrim) was hovered at 360 and 320 px, and on the website at 1280, 390, 360 and 320 px: its tooltip shows after
  the delay and stays inside the window. On 09, Tab shows the + button's tooltip at once, Escape hides it, and the next Tab shows Menu's.
  The calibration note shows on exactly the results drawn before anyone voted (05b, 09, 09b, 09c, 11), and every
  explanation ends with the helpful question, with both buttons unpressed.
- Every piece of text and every control name of each Pass 7.5 screen was looked for in the same Pass 7.6 screen. What
  changed is only what this pass meant to change: the line under the number on results without a fact-check, and the +
  button's name, New check, which is now Check another post.
- Motion sampled with the Web Animations API, with and without reduced motion; the progress hint and Cancel checked at 3 s
  and 20 s.
