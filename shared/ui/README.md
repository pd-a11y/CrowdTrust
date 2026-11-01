# CrowdTrust UI, Pass 7.5

Pass 7.5 is Pass 7.4 with its open items closed. Pass 7.1's look and home stay the final design.

1. **Forgot password.** 14f has Forgot password under the password field. It opens 14g, Reset your password (the email,
   then Send link), and then 14h, Check your email: “If an account uses sample.reader@example.com, a link to choose a new
   password is on its way.”, with Back to sign in, Resend the link and Use a different email. The link in that email opens
   28 on the website, Choose a new password; Save password gives 28b, Password saved, with Sign in. A link that has expired
   or been used opens 28c, This link no longer works, with Get a new link.
2. **Sign in on the website.** Sign in in the header, signed out, opens 27: the choice from 25c, as a dialog over the page.
   Use email opens 27b, 14f's sign-in with Forgot password. Create an account and Forgot password go on with the panel's
   sheets (14b to 14d, 14g and 14h), as dialogs.
3. **Your votes rows are links.** Each row in 19c and 26 opens the post's result. In 19c Sample B's row opens 13, where its
   score has changed since the reader last saw it; the results of the other two posts aren't drawn. At rest the rows look
   as before: the whole row is the target, the post text underlines on hover, and the row takes the focus outline.
4. **A space after the handle.** In the rows of Needs votes and Your votes (24, 19c, 26, 26b) a real space follows the
   handle, in place of an 8 px margin, so the row reads and copies as words and the SVG keeps the handle and the text in
   one text layer. The gap is now one word space.
5. **The panel's paste box is named by what you see.** In 01, 20 and 20b its accessible name is its placeholder, “Paste a
   link to a post, or the text itself” (WCAG 2.5.3), as on the website home. In 04 the visible “Paste the text instead”
   above it is now its label element. Nothing looks different.
6. **The gallery draws the 390 px frames at full size.** In `index.html` only the 1280 px frames are at half size.
7. **How it works has no sideways scroll below 390 px.** The chart scales down with the page, and its hidden data table
   sits in a hidden box, because a table can't be squeezed to 1 px. At 1280 and 390 px nothing changes.

The SVG package was exported again too; its README lists the new and changed files.

Heights: every Pass 7.4 screen keeps its height except 14f, whose sheet grows from 312 to 340 px with the Forgot
password line; the score stays in view above it. The new sheets, 14g and 14h, are 260 and 278 px, shown in a 700 px
window. The new website pages are 28 (484 / 460 px at 1280 / 390), 28b (372 / 374 px) and 28c (444 / 374 px); 27 and 27b
are shown in a 1280 × 800 and a 390 × 844 window.

Files: 7 new screens, `14g-reset-password.html`, `14h-check-email.html`, `27-sign-in.html`, `27b-sign-in-email.html`,
`28-new-password.html`, `28b-password-saved.html`, `28c-link-expired.html`. Changed: `components.css` (two fixes marked
Pass 7.5, and new styles at the end), `components.html` (the new parts), `index.html` (the new screens, and the 390 px
frames at full size), `01-no-post-selected.html`, `04-couldnt-read.html`, `20-service-busy.html` and
`20b-rate-limited.html` (the paste box’s name), `14f-sign-in-email.html` (Forgot password), `19c-your-votes.html`,
`26-account.html` and `26b-delete-account.html` (rows that are links, and the space after the handle),
`24-needs-votes.html` (the space), `21-home.html`, `21b-home-couldnt-read.html` and `22-result.html` (Sign in opens 27),
and `23-how-it-works.html` (Sign in opens 27; the chart’s hidden table). Every other file is the same as in Pass 7.4.

This package supersedes the screens and component cards in the CrowdTrust design system, which are still in the Pass 3 look.

Plain HTML and CSS for the CrowdTrust side panel (a Chrome extension) and its companion website, with a little vanilla
JavaScript for the marker glide and the progress bar. No framework and no build step.

Pass 7.1 is the approved Pass 7 plus three fixes: the delete button in 19b is ink, the sample data follows one timeline,
and the privacy notice (14b) and How it works list what is kept. Pass 7.3 added decision D4 (a “False” rating gives 10),
the fuller record on Ethereum and the home field's name. Pass 7.4 filled eight design gaps: the menu, signing in with
email, Your votes, Checked anyway, the website's message for a link it can't read, the website's account page, the
related fact-check's link, and where How your vote is weighted leads.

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
js/ct.js                   marker glide and progress bar (vanilla JavaScript, no dependencies)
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
| `screens/panel/02-right-click.html` | 02 Right-click on a post | The menu item on a post on X; the panel opens straight into 03 on that post. | Illustration, 800 px wide |
| `screens/panel/03-checking-first-seconds.html` | 03 Checking, first seconds | Sample B, about 1 second into its first check on 12 Oct. | 190 + 40 = 230 |
| `screens/panel/04-couldnt-read.html` | 04 Couldn’t read the post | A link to a private or deleted post. | 382 + 40 = 422 |
| `screens/panel/05-no-checkable-claim.html` | 05 No checkable claim | Sample C, a personal update. | 252 + 40 = 292 |
| `screens/panel/05b-checked-anyway.html` | 05b Checked anyway | Sample C on 13 Oct after Check anyway on 05: scored, and marked so. | 617 + 40 = 657 |
| `screens/panel/06-scoring.html` | 06 Scoring | Sample B, about 4 seconds into its first check on 12 Oct. | 218 + 40 = 258 |
| `screens/panel/07-fact-check-applies.html` | 07 Fact-check applies | Sample A after the 13 Oct recheck matched Sample Fact Desk’s rating. | 499 + 40 = 539 |
| `screens/panel/07d-how-this-score-was-built.html` | 07d How this score was built | Details behind 07: Sample A. | 644 + 40 = 684 |
| `screens/panel/08-related-fact-check.html` | 08 Related fact-check, not applied | Sample B on 13 Oct, with a related fact-check from 3 Oct. | 652 + 40 = 692 |
| `screens/panel/09-mostly-machine.html` | 09 Mostly machine | Sample B on 12 Oct, before anyone has voted. | 569 + 40 = 609 |
| `screens/panel/10-crowd-has-a-say.html` | 10 Crowd has a say | Sample D on 13 Oct: voters at medium weight, before you vote. | 569 + 40 = 609 |
| `screens/panel/11-pasted-text.html` | 11 Pasted text | Sample B’s wording pasted from a chat on 13 Oct. | 539 + 40 = 579 |
| `screens/panel/11d-how-this-score-was-built.html` | 11d How this score was built | Details behind 11: pasted text. | 641 + 40 = 681 |
| `screens/panel/12-waiting-for-fact-check.html` | 12 Waiting for a fact-check | Sample B on 13 Oct, signed in. | 569 + 40 = 609 |
| `screens/panel/13-score-changed.html` | 13 Score changed since last view | Sample B after Sample Fact Desk’s fact-check on 14 Oct. | 593 + 40 = 633 |
| `screens/panel/14-sign-in.html` | 14 Vote, signed out | Sample B on 13 Oct: Real tapped while signed out. | Sheet 210 px, shown in a 700 px window |
| `screens/panel/14b-privacy-notice.html` | 14b Privacy notice | First sign-up on 13 Oct, after choosing Google or email. | Sheet 440 px, shown in a 700 px window |
| `screens/panel/14c-sign-up-email.html` | 14c Sign up with email | Use email chosen, privacy notice agreed. | Sheet 334 px, shown in a 700 px window |
| `screens/panel/14d-verify-email.html` | 14d Verify email | Account created with email, not yet verified. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/14e-sign-in-failed.html` | 14e Sign-in failed | Google sign-in failed. | Sheet 256 px, shown in a 700 px window |
| `screens/panel/14e2-sign-in-cancelled.html` | 14e2 Sign-in cancelled | Variant of 14e: the Google window was closed. Only the act group changes. | 569 + 40 = 609 |
| `screens/panel/14f-sign-in-email.html` | 14f Sign in with email | Sign in chosen on 14c, or Use email on 25c. | Sheet 340 px, shown in a 700 px window |
| `screens/panel/14g-reset-password.html` | 14g Reset password | Forgot password chosen on 14f. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/14h-check-email.html` | 14h Check your email | Send link chosen on 14g. | Sheet 278 px, shown in a 700 px window |
| `screens/panel/15-vote-signed-in.html` | 15 Vote, signed in | Sample B on 13 Oct, before voting, keyboard focus on Real. | 569 + 40 = 609 |
| `screens/panel/16-voted.html` | 16 Voted | Sample B on 13 Oct, after voting Real. | 549 + 40 = 589 |
| `screens/panel/16d-how-this-score-was-built.html` | 16d How this score was built | Details behind 16: Sample B on 13 Oct, after voting. | 623 + 40 = 663 |
| `screens/panel/17-cant-vote.html` | 17 Can’t vote | Sample B on 13 Oct, too many votes. | 549 + 40 = 589 |
| `screens/panel/18-score-history.html` | 18 Score history | Sample B, opened from 13 a few minutes after the 14 Oct fact-check. | 490 + 40 = 530 |
| `screens/panel/19-account.html` | 19 Account | Signed in, opened from the menu. | 384 + 40 = 424 |
| `screens/panel/19b-delete-account.html` | 19b Delete account | Delete account tapped on the account page. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/19c-your-votes.html` | 19c Your votes | Opened from Your votes on 19, on 14 Oct: two posts from Needs votes, then Sample B, now 10 after its fact-check. | 508 + 40 = 548 |
| `screens/panel/20-service-busy.html` | 20 Service busy | Pasted text kept after Check; the service is busy. | 340 + 40 = 380 |
| `screens/panel/20b-rate-limited.html` | 20b Rate-limited | Variant of 20: too many checks in a short time. | 340 + 40 = 380 |
| `screens/panel/25-menu-signed-out.html` | 25 Menu, signed out | Menu tapped on Sample B’s result on 13 Oct, signed out. | Sheet 225 px, shown in a 700 px window |
| `screens/panel/25b-menu-signed-in.html` | 25b Menu, signed in | Menu tapped on Sample B’s result on 13 Oct, signed in. | Sheet 253 px, shown in a 700 px window |
| `screens/panel/25c-sign-in-from-menu.html` | 25c Sign in from the menu | Sign in chosen on 25. Use email opens 14f. | Sheet 210 px, shown in a 700 px window |

Website pages are responsive: one file each, with the wide layout from 720 px.

| File | Page | What it shows | Page height at 1280 / 390 px |
|---|---|---|---|
| `screens/web/21-home.html` | 21 Home | The home page, with the example result (Sample B on 13 Oct). | 922 / 1022 |
| `screens/web/21b-home-couldnt-read.html` | 21b Home, link not read | Check with a link that can’t be read: the link stays in the field, with the message under it. | 956 / 1078 |
| `screens/web/22-result.html` | 22 Result page, pasted text | A result for Sample B’s wording pasted on 13 Oct. | 626 / 773 |
| `screens/web/23-how-it-works.html` | 23 How it works | How the score works, its limits, the record on Ethereum and your data. | 2727 / 3416 |
| `screens/web/24-needs-votes.html` | 24 Needs votes | Posts with few votes so far; signed in. | 627 / 897 |
| `screens/web/26-account.html` | 26 Account | Signed in, opened from the Account button in the header: your votes, sign out and delete account. | 822 / 1048 |
| `screens/web/26b-delete-account.html` | 26b Delete account | Delete account clicked on 26: the same question as 19b. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/27-sign-in.html` | 27 Sign in | Sign in clicked in the header, signed out: 25c’s choice, as a dialog over the page. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/27b-sign-in-email.html` | 27b Sign in with email | Use email chosen on 27: 14f’s sheet, as a dialog. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/28-new-password.html` | 28 Choose a new password | Opened from the link that 14h sends. | 484 / 460 |
| `screens/web/28b-password-saved.html` | 28b Password saved | Save password clicked on 28. | 372 / 374 |
| `screens/web/28c-link-expired.html` | 28c Link no longer works | The link from 14h opened after it expired or was used. | 444 / 374 |

Every default panel state fits 700 px at 360 px. At 320 px, the narrowest side panel, these go over:
07d (738 px), 08 (750 px). 08 was accepted over 700 at 320 px in Pass 6; 07d is a details page, not a default
state. No new state goes over. In 14b at 320 px the sheet covers the number but leaves the post visible.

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

## Screens by user story

The screens in the order a reader meets them, one user story at a time. Each screen is listed once, where it first comes
up.

**1. Check a post on X.** As a reader on X, I want to check a post before I share it. Right-click the post and choose
Check with CrowdTrust (02): the panel opens on 03, checking, then 06 from about 3 seconds, then the result, 09 (Sample B
on 12 Oct: 48, Uncertain, no votes yet). A private or deleted post gives 04, where the text can be pasted instead.

**2. Check a link or text from anywhere.** As a reader, I want to paste a link or a post's text and check it. The toolbar
icon with no post open gives 01: paste, Check, then 03 and 06 as above, and the result for pasted text, 11. When
CrowdTrust is busy (20) or too many checks were made (20b), the text stays in the box with Try again. On the website the
home (21) does the same: Check gives the result page (22), or 21b when a link can't be read.

**3. Understand the score.** As a reader, I want to see what the number means and what moved it. Every result has the
Trust Index, its band, a line on what that number has meant in tests, and What moved it from 50. How this score was built
opens the details: 16d, 07d and 11d. How it works (23) explains the number, the bands, the evidence and its limits.

**4. A post with no claim to check.** As a reader, I want to know when a post can't be scored, and check it anyway if I
disagree. 05 says so; Check anyway gives 05b, a normal result marked “Checked anyway.”

**5. Fact-checks come first.** As a reader, I want a published fact-check to set the score. 12: no fact-check yet,
rechecked daily. 08: a fact-check of a different claim, linked from its claim, that doesn't change the score. 07: a
fact-check applies (Sample A, “False”, 10), with the score it would have had without it in 07d. 13: the score changed
since the reader last looked (Sample B on 14 Oct, from 51 to 10).

**6. Vote.** As a reader, I want to vote Fake or Real while there's no fact-check, so that the crowd counts. 10 shows voters
at medium weight before you vote. Voting signed out (14) opens Sign in to vote: Continue with Google or Use email. A first
sign-up shows the privacy notice (14b); with email, 14c makes the account and 14d asks to verify it. Google can fail (14e)
or be cancelled (14e2). An account made with email signs in on 14f; Forgot password opens 14g, then 14h, and the link in
the email opens 28 on the website, then 28b, or 28c when the link is old. Signed in: 15, about to vote (keyboard focus on
Real); 16, voted, with the vote's weight; 16d, the details, recorded on Ethereum. 17: too many votes, try again later.

**7. Account.** As a signed-in reader, I want to see my votes and manage my account. Menu, in the post header, opens 25
signed out or 25b signed in. 25: Sign in opens 25c, where Use email opens 14f. 25b: Account opens 19. On 19, Your votes
opens 19c, where a row opens that post's result (Sample B's opens 13); How your vote is weighted opens How it works at
Three kinds of evidence, in a new tab; Delete account opens 19b. On the website, signed in, the Account button opens 26,
where Delete account opens 26b; signed out, Sign in opens 27, then 27b.

**8. Find posts that need votes.** As a signed-in reader on the website, I want to find posts with few votes. Needs votes
(24) lists them, fewest votes first; Vote opens that post's result page, laid out as 22 with its vote row.

**9. Trust the history.** As a reader, I want to know a score's history can't be quietly rewritten. Score history (18)
marks each change On chain, with View record on Sepolia Etherscan, or Pending; the details screens end “Recorded on
Ethereum on …”; How it works explains the record.

Not designed yet: the page that 14d's verification link opens; the website's own drawings of 14b to 14d, 14g and 14h,
which are the panel's sheets shown as dialogs; the privacy policy; and the results of the other sample posts that the
rows of Your votes and the Vote links open.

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
| 12 Oct 2026 | First checked, no votes yet | 48 | 02, 03, 06, 09; history entry “First checked”, on chain |
| 13 Oct 2026 | Votes arrive: Voters +3 at 7% weight. The reader signs up and votes Real. | 51 | 08, 12, 14 to 17 with 14b to 14h, 16d (recorded on Ethereum on 13 Oct 2026), the menu (25 to 25c), home example (21, 21b, 27, 27b), Needs votes (24); history entry “Voters”, on chain |
| 14 Oct 2026 | Sample Fact Desk rates it “False” | 10 | 13, 18 (the history entry is Pending, because fact-check changes are recorded within about 15 minutes); Your votes (19c, 26, 26b) |

Fact-checks are looked up daily for 30 days after the first check, so 16d reads “Rechecked daily until 11 Nov 2026.”
Only 13, 18 and Your votes come after the fact-check on 14 Oct; every other state is dated 12 or 13 Oct.

### The other samples

| Sample | Post | Story | Screens |
|---|---|---|---|
| A | `@sample_health_tips`, 12 Oct 2026: “Drinking warm lemon water every morning cures type 2 diabetes. Doctors won’t tell you this.” | First checked 12 Oct: model score 24, voters −3, so 21. The daily recheck on 13 Oct matched Sample Fact Desk’s 28 Sep 2026 rating “False”, so 10. Recorded on Ethereum on 13 Oct 2026. | 07, 07d |
| Pasted text | Sample B’s wording, pasted from a chat on 13 Oct 2026 | 54: Post text +4, no votes yet, no author to score. Recorded on 13 Oct 2026; rechecked daily until 12 Nov 2026. | 11, 11d, 22 |
| D | `@sample_ferry_news`, 13 Oct 2026: “The harbour ferry will run every 15 minutes from Monday, the operator says.” | 57: Author’s record +3, Post text −2, voters at medium weight (shown after you vote). Its own post, so B’s timeline stays whole. | 10 |
| C | `@sample_reader`, 13 Oct 2026: a personal update | No checkable claim, so no score (05). After Check anyway: 52, Author’s record 0, Post text +2, no votes yet (05b). | 05, 05b |

The related fact-check in 08 (Sample Fact Desk, 3 Oct 2026, “Mostly false”, about free buses for students) is about a
different claim and doesn't change the score. The website's Needs votes list adds three more sample posts (44, 62, 38).

Your votes (19c, 26, 26b) is seen after the fact-check. The reader signed up on 13 Oct to vote Real on Sample B, and on
14 Oct voted on two posts that Needs votes listed on 13 Oct: Real on `@sample_weather_desk` (44) and Fake on
`@sample_transit_watch` (62). Newest first, so Sample B, now 10 and Fake, comes last.

### Rules the samples follow

- Bands: Fake 0 to 29, Uncertain 30 to 69, Real 70 to 100.
- The line under the number: Very likely false (0 to 14), Likely false (15 to 29), Leans false (30 to 44), Evenly balanced
  (45 to 55), Leans true (56 to 69), Likely true (70 to 84), Very likely true (85 to 100), then how often posts scored near
  that number turned out true, rounded to the nearest 10 (“About half” near 50).
- What moved it from 50: at most three rows on one zero line, 4 px per point, scaled down when a value is above 10 so the
  longest bar is 40 px. Before you vote, Voters shows only its weight level.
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
