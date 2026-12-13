# CrowdTrust UI, Pass 7.10

Pass 7.10 adds two things to Account and Your votes, so that a voter sees, privately and plainly, where they stand and
how the weight of their vote grows. A new account’s vote counts for little at first. Its weight grows only when one of
its votes matches a fact-check that is published later (FR-CR-4 to FR-CR-6; an account is new until one of its votes
has been settled, FR-VT-3), and that can take days or weeks. Everything else is as in Pass 7.9.1. This is a candidate:
the SVG package and the design system follow once it is confirmed.

1. **Your vote weight, on Account** (19, and 26 on the website). A short block under the email address, above the
   links and buttons. How your vote is weighted moves into it; the hint that stood under that link was the block’s
   first sentence.
   - Nothing settled yet (19e, 26c): “New accounts start with a small weight. It grows when a vote of yours matches a
     published fact-check.”
   - After settlement (19f, 26d): “2 of your votes matched published fact-checks; 1 didn’t.” The sentence always says
     how many matched, and None when none did: “None of your votes matched a published fact-check; 1 didn’t.” (19 and
     26). It says how many didn’t only when any did: “3 of your votes matched published fact-checks.” With one match it
     reads “1 of your votes matched a published fact-check.” `components.html` shows each.
   - No number for the reader’s own weight, and no points, badges, streaks, ranks or comparison with anyone else.
2. **How each vote settled, in Your votes** (19c, and the same list on the website’s 26). Each row keeps what it had and
   ends with one line more: Waiting for a fact-check, Matched the fact-check, Didn’t match the fact-check, Not counted
   for your weight, or No fact-check found. Each has an icon and words of its own. The two that change the weight are
   in ink, the other three in grey; no band colour is used, so red, grey and green still mean the bands alone. 19c2 and
   26d list six votes that show all five lines; 19c3 is the list before the first vote, as 26c is on the website.
3. **Three icons**, drawn as the others were: `check` (Matched), `block` (Not counted) and `search_off` (No fact-check
   found). Waiting takes the clock that already means no fact-check yet, and Didn’t match takes the cross of Close.

Frames: 19, 19b, 19d, 19c, 26 and 26b are redrawn with the block, the lines or both; 19e, 19f, 19c2, 19c3, 26c and 26d
are new. 19c already ends in a letter, so its two new states are 19c2 and 19c3, as 14e2 follows 14e. The existing
frames are the reader on 14 Oct: Sample B’s vote didn’t match its fact-check and the other two are waiting, so 19 and 26
read “None of your votes matched a published fact-check; 1 didn’t.” 19e, 19c3 and 26c are a new account before its
first vote; 19f, 19c2 and 26d are the reader on 20 Nov. The side panel now has 64 states, the website 34 pages.

Still open, and drawn with placeholders: every string above, and the service’s names for the five kinds and the two
counts (see Notes on particular files). `tokens.css`, `tokens.json` and `js/ct.js` are as they were; `components.css`
has new rules at the end and has lost the hint’s rule.

Pass 7.9.1 changes one thing in the word details that Pass 7.9 added (FR-OP-3): the button’s label follows the section,
not what the section holds. Whenever the section is open (16e to 16h, 22i to 22l) the button reads Hide words; closed, it
reads Which words mattered. Hide words closes the section in every state, and opening it again asks the service again:
nothing is kept from the last time. Each group of words is now an ordered list, so a screen reader gives the rank that
the hidden bars show. Everything else is as in Pass 7.9, which was sent as a preview; this is the first full package
with the word details.

Confirmed for this pass:

- 11d carries the closed button, as 07d, 09f, 16d and 22e do.
- The panel’s states were checked at 320 px as well as at 360 px: nothing scrolls sideways, no line of the section ends
  on one word, and the heights at both widths are under Screens and states.
- The progress bar of 16e and 22i follows the existing bar’s rule under reduced motion: it is redrawn once a second and
  doesn’t move in between.
- This README, the table of screens and states, `index.html` and the SVG package are all at Pass 7.9.1.

Pass 7.9 adds one optional feature of the system design, word details in How this score was built (FR-OP-3; table 4.5 of
the report). It starts from Pass 7.8.1 and changes nothing else: the result screen is untouched.

When the reader asks, the details page shows which words of the post’s text read more like true posts or more like false
ones. The service works this out only on request, through a call of its own (`GET /posts/{post_id}/explanation`), so a
result and its three reasons arrive exactly as before.

1. **One line more on every details page** (07d, 09f, 11d and 16d; 22e on the website). Under the Post text row’s
   sentence stands a text button, Which words mattered. It is closed until the reader presses it, so each of these pages
   gains that line, 32 px, and nothing else.
2. **The section it opens**, in place: under the Post text row and above the rule before Model score. The rest of the
   page stays as it is and scrolls if it has to. While the section is open the button reads Hide words. Its four states
   are drawn on 16d (16e to 16h) and on the website’s dialog (22i to 22l, at 1280 and 390 px):
   - *Working* (16e, 22i): “Working out which words mattered…” and the progress bar the system already has. No estimate.
   - *Shown* (16f, 22j; status `ready`): two groups, “Reads more like true posts” and “Reads more like false posts”,
     each a muted label and a short ordered list of at most five words, largest first. A row is the word as written in
     the post, then a bar whose length is its relative weight. No numbers and no plus or minus. A group with no words
     is left out. Under the groups: “These show direction and relative size only. They don’t add up to the points
     above.”
   - *Not available* (16g, 22k; status `unavailable`): “Word details aren’t available for this post.” Nothing to press
     in the section.
   - *Busy or rate-limited* (16h, 22l; `service_unavailable`, `rate_limited`): “CrowdTrust is busy right now. Try again
     in a moment.” or “Too many checks in a short time. Try again in a minute.”, with Try again. The line stays inside
     the section and never takes the page’s place.
3. **No new tokens, fonts or icons, and no band colours.** The bars are the reasons’ bars, in muted ink; the group’s
   label carries the direction. The words are body text.
4. **`js/ct.js` gains the button’s behaviour** (`CT.words`): `aria-expanded` and the label follow the section; each time
   it opens, and on Try again, the section gets its line and the bar, the line is announced, the bar runs, and the event
   `ct-words-ask` tells the client to ask the service. What the answer looks like is the client’s to fill in.

Still open, and drawn with placeholders: every string above, and the number of words in a group (five).

Files: 8 new screens, the panel’s `16e-working-out-the-words.html`, `16f-words-shown.html`,
`16g-words-not-available.html` and `16h-words-service-busy.html`, and the website’s `22i-working-out-the-words.html`,
`22j-words-shown.html`, `22k-words-not-available.html` and `22l-words-service-busy.html`; changed: the five details
pages named in 1, `components.css` (new rules at the end), `js/ct.js`, `components.html` (a new section, Which words
mattered, and the dialog in Website parts), `index.html` and this README. The side panel now has 60 states, the website
32 pages. `tokens.css` and `tokens.json` are as they were. Since the preview of Pass 7.9: the thirteen screens that carry
the button each gained a `template` with the asking state; 16e, 16g, 16h, 22i, 22k and 22l read Hide words; the lists of
16f and 22j are ordered; `js/ct.js`, `components.html`, `index.html` and this README follow. `components.css` is as in
the preview.

Pass 7.8.1 brings the screens in line with Chapter 4 of the report (System design) as it stood on 20 Nov 2026. Four
things change; everything else is Pass 7.8.

1. **Where the data is stored** (14b, 27c, 30; section 4.1.7 of the report). The privacy notice says “Sign-in is run by
   Google in the United States. Everything else is stored in Singapore.”, in a paragraph of its own. The policy also
   names what sign-in keeps there (the email address, the password in hashed form if there is one, the name and profile
   photo of those who sign in with Google) and still excepts the record on Ethereum. Firebase Authentication runs only
   from US data centres; the database and the request logs are in Singapore.
2. **A check that can’t be retried** (20c; table 4.5, `check_failed`). After three failed checks of one post the answer
   stands until the model changes, so 20c no longer offers Try again. It says “CrowdTrust can’t check this post. The
   service is working, so trying again won’t help. Change the text, or check another post.”, and its button is Check
   another post. The text stays in the box; once changed, it is another post.
3. **A link CrowdTrust doesn’t open** (04d, new; `unsupported_link`). A short link such as t.co, or a link to another
   site: the link stays in the box under “Can’t use this link”, with what to paste instead.
4. **The details behind 09e** (09f, new). How this score was built for a post whose author’s record was removed: the row
   stays and reads “removed”, with “Removed at the author’s request, so it isn’t scored.”

Files: 2 new panel states, `04d-link-not-supported.html` and `09f-how-this-score-was-built.html`; changed:
`14b-privacy-notice.html`, `20c-check-failed.html`, `27c-privacy-notice.html`, `30-privacy.html`, `index.html`, the icon
list and this README. With Pass 7.8.1 the side panel had 56 states and the website 28 pages. Every other file was as
in Pass 7.8, `components.html`, `components.css`, `tokens.css`, `tokens.json` and `js/ct.js` among them.

Pass 7.8 goes back to the Pass 7.1 home, keeps the pages Pass 7.7 added, finishes the result page, fixes what a review of
every other page found, and follows the system design as it was revised on 13 and 14 Nov 2026.

1. **The home is the Pass 7.1 home again.** It opens with the task: the yellow band with the title, the paste box and
   Check, and under it the Example result card with Try this example. Pass 7.7’s home (trial E: the side panel on a yellow
   tile, a 76 px title, the scale and three sections) is withdrawn, with its tokens and styles: in review the simpler page
   was preferred, because it gives the box first. At rest 21 and 21b are as in Pass 7.6, with one line added under the box
   (item 8). 21c and the dialogs 27 to 27g, which Pass 7.7 drew over trial E, are redrawn over this home; in 21c the
   progress bar stands where the box and Check were, in a card that is exactly as tall, so nothing under it moves.
2. **The example plays its check once.** When the Example result card comes into view, its right half shows Checking this
   post… and a bar that fills in 2.2 s, then cuts to the result, and the marker glides. It uses the two motions the system
   already has, plays once and leaves the page exactly as drawn; the box above it works throughout. One line in the head
   of 21 asks for it, and without that line the page is still (see Motion).
3. **Enter checks.** In every paste box, on the website and in the panel, Enter does what Check does and Shift+Enter
   starts a new line.
4. **The result page is finished.** How this score was built and Score history open as dialogs (22e, 22f) with the
   panel’s 11d and 18 inside. A long text shows its first eight lines with Show all under it (22g), and all of it with
   Show less (22h).
5. **What the review found is fixed.** A page fills its window, so the footer of a short page sits at the window’s bottom
   edge, no longer in the middle of it (22, 22b, 24, 28 to 28c, 29, 29b). How it works no longer scrolls sideways between
   720 and 959 px. The rows of Needs votes and Your votes show two lines of the post from 720 px, and their scores start
   at the same place. Your votes in the panel (19c) keeps its rows when the file is opened in a desktop browser, where it
   had lost every post’s text. Report a problem on the result page (22c) no longer offers the choice about a fact-check on
   a result that has none. Under 360 px the signed-out header’s links take a row of their own. The footer’s links are
   44 px targets. The result page has one `main` element.
6. **The privacy policy gives no contact address.** Its last section is Requests: an author’s request and a wrong result
   both go through Report a problem, and it says the team doesn’t reply (30).
7. **A fix in `js/ct.js`**, in the code since Pass 7.1. Stopping a progress bar cancelled its timer twice, as a timeout
   and as an animation frame, which could cancel another timer on the page that happened to have the same number. The
   screens in this package have no other timers, so nothing showed; a front end with timers of its own could lose one now
   and then. `CT.progress` now cancels only its own handle. If an earlier `ct.js` is in use, take this one.
8. **What the revised system design changes.**
   - *09b and 09c are gone.* The rows of What moved it from 50 are the factors’ exact contributions and are computed
     with the score, so a result never arrives without its reasons. `reasons_status`, the polling and the two states
     existed for word-level reasons, which the design doesn’t show. Their line’s class, `ct-reasons__later`, left the
     style sheet with them.
   - *One set of words.* The score without its fact-check takes its band word: “Without the fact-check, it would be 21
     (Fake).” in 07, “… 51 (Uncertain).” in 13. The seven finer words (Likely false, Evenly balanced and the rest) are gone.
   - *20b* says Try again in a minute, which is the limit’s window.
   - *A private post gets no paste box* (04c): only public posts are read. 04 is now a post that was deleted or can’t be
     found, and keeps Paste the text instead; the website’s 21b says the same.
   - *Seven states the design lacked*: 06b, a check past 20 seconds, with Taking longer than usual and Cancel; 09e, the
     author’s record removed at the author’s request; 12c, the daily rechecks ended after thirty days without a
     fact-check; 20c, a check that failed (redrawn in Pass 7.8.1); 20d, no connection; 20e, an answer this version
     doesn’t know, which is the fallback for unknown values; and a line under every paste box, “Paste public posts only.
     Pasted text is stored with its result.”
   - *Where the data is stored*: the privacy notice (14b, and 27c on the website) and the policy (30) say Singapore;
     since Pass 7.8.1 they also say where sign-in is run.

Files: 4 new website pages, `22e-how-this-score-was-built.html`, `22f-score-history.html`, `22g-long-text.html` and
`22h-long-text-shown.html`; 7 new panel states, `04c-post-is-private.html`, `06b-taking-longer.html`,
`09e-author-record-removed.html`, `12c-rechecks-ended.html`, `20c-check-failed.html`, `20d-no-connection.html` and
`20e-unknown-answer.html`; 2 removed, `09b-reasons-pending.html` and `09c-reasons-unavailable.html`. With Pass 7.8 the
side panel had 54 states, the website 28 pages. Changed: `tokens.css` (Pass 7.6’s again; `tokens.json` never carried
trial E’s tokens and is unchanged), `components.css` (Pass 7.6’s less one rule, with a Pass 7.8 block at the end),
`js/ct.js`, `components.html`, `index.html`, the icon list (`assets/icons/material-symbols-used.md`, where each icon is
used), the home and what is drawn over it (21 to 21c, 27 to 27g), the result page (22, 22c, 22d), the privacy policy
(30), and in the panel: the seven states with a paste box (01, 01b, 01c, 04, 04b, 20, 20b), which gain the line under
the box and are 42 px taller at 360 px; 07, 13, 25d and 25e (the band word); 14b (where the data is stored); and 19c (8
px taller at 360 px). Every other file was as in Pass 7.7.

The SVG package was exported again too; its README lists the new and changed files. The CrowdTrust design system holds
the same tokens, components and screens as this package.

Pass 7.7 added the pages the implementation needed, and they stay: 29 and 29b, what the verification link in 14d’s email
opens, when Firebase’s action link points at the website; 27c to 27g, the sign-up and recovery sheets (14b, 14c, 14d, 14g,
14h) as the website draws them, dialogs over the home like 27 and 27b; 22c and 22d, Report a problem and Report sent over
the result page (FR-CL-8); 30, the privacy policy, in How it works’ layout, from NFR-PR-1 to NFR-PR-7, table 4.4 and 4.1.7;
and 21c, the home while a check runs. Every Privacy link (the Menu, the account pages, the privacy notice, How it works,
the footer) opens 30; from the panel, in a new tab, like How it works.

Pass 7.6.1 added 10c, Voters at high weight before you vote, the third weight level of FR-VT-5 and section 3.6 (low under
20% of the score, medium 20 to 49%, high from 50%). Pass 7.6 put trial C on every screen and added the states the system
design and Chapter 4 describe; Pass 7.1’s look stays the final design:

1. **The post header is one row.** It keeps its two icon buttons, + and Menu, and each names itself in a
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
   reasons_status; both removed in Pass 7.8), 10b (voters divided, low_weight_reason split), 12b (fact-checks not
   searched yet, fact_check.searched false), 19 and 19d (a note for shared computers under Sign out, and Clear data on
   this device), 25d and 25e (Report a problem, and Report sent, FR-CL-8), 22b on the website (a result link with no
   result, not_found), and the note under Sign out on the website's account page (26).

Plain HTML and CSS for the CrowdTrust side panel (a Chrome extension) and its companion website, with a little vanilla
JavaScript for the marker glide, the progress bar, Escape on tooltips, Enter in the paste box, the home example’s replay,
Show all on a long post and the Which words mattered button. No framework and no build step.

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
- The home’s example plays its check once (Pass 7.8). In 21 the result (`ct-verdict`) and a checking block
  (`ct-example__checking`, `aria-hidden="true"`) share one grid cell, `ct-example__stack`, marked `data-ct-replay`, and a
  one-line script in the head adds class `ct-replay` to `<html>` before the first paint, unless reduced motion is on.
  Leave that line out and the example is simply the result. 21b, 21c and the dialogs over the home are still.
- A result page’s post has a Show all button after its text (`ct-post__more`, with `aria-controls` naming the text),
  hidden while the text is whole. `js/ct.js` counts the lines and shows it for a text of twelve lines or more.
- Which words mattered (Pass 7.9 and 7.9.1, optional: FR-OP-3). In How this score was built the Post text row ends with a
  button, `ct-words__toggle`; the section it controls, `ct-words`, which is `hidden` and empty until the button is pressed;
  and a `template`, `ct-words__asking`, that holds the section’s asking state, a line and the progress bar. `js/ct.js`
  does the rest of the page’s part: each time the section opens, and when Try again is pressed, it puts the asking state
  in the section, announces the line, runs the bar and sends the event `ct-words-ask` from the section. On that event ask
  `GET /posts/{post_id}/explanation`, then put the answer in the section, as 16f, 16g or 16h show it. Keep nothing: the
  next opening asks again. The bar stops by itself when the answer takes its place.
- Your vote weight and how each vote settled (Pass 7.10) need no script. Account’s block, `ct-weight`, takes the new
  account’s sentence while `GET /me` says `is_new_account`, and otherwise the counts of the account’s settled votes, as
  the rule under Notes on particular files gives them. Each row of Your votes ends with `ct-needs__settle` and the
  modifier of its kind, from `GET /me/votes`: `--waiting`, `--matched`, `--not-matched`, `--not-counted` or
  `--no-fact-check`, with the icon and the words that `components.html` shows. The field names are placeholders.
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
js/ct.js                   marker glide, progress bar, Escape on tooltips, the paste box’s keys, the example’s replay,
                           Show all and Which words mattered (vanilla JavaScript, no dependencies)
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
| `screens/panel/01-no-post-selected.html` | 01 No post selected | Toolbar icon clicked with no post open. | 394 + 40 = 434 |
| `screens/panel/01b-nothing-to-check.html` | 01b Nothing to check | Check chosen with the box empty. | 450 + 40 = 490 |
| `screens/panel/01c-too-long.html` | 01c Too long to check | Check chosen with a whole article pasted, 5,196 characters. | 450 + 40 = 490 |
| `screens/panel/02-right-click.html` | 02 Right-click on a post | The menu item on a post on X; the panel opens straight into 03 on that post. | Illustration, 800 px wide |
| `screens/panel/03-checking-first-seconds.html` | 03 Checking, first seconds | Sample B, about 1 second into its first check on 12 Oct. | 190 + 40 = 230 |
| `screens/panel/04-couldnt-read.html` | 04 Couldn’t read the post | A link to a post that was deleted or can’t be found. | 424 + 40 = 464 |
| `screens/panel/04b-x-didnt-respond.html` | 04b X didn’t respond | A link to a public post, Sample D’s, pasted while X wasn’t responding. | 424 + 40 = 464 |
| `screens/panel/04c-post-is-private.html` | 04c Post is private | A link to a private post: no paste box, because only public posts are read. | 230 + 40 = 270 |
| `screens/panel/04d-link-not-supported.html` | 04d Link not supported | A short link pasted in the box (unsupported_link): the link stays, with what to paste instead. | 446 + 40 = 486 |
| `screens/panel/05-no-checkable-claim.html` | 05 No checkable claim | Sample C, a personal update. | 252 + 40 = 292 |
| `screens/panel/05b-checked-anyway.html` | 05b Checked anyway | Sample C on 13 Oct after Check anyway on 05: scored, and marked so. | 671 + 40 = 711 |
| `screens/panel/06-scoring.html` | 06 Scoring | Sample B, about 4 seconds into its first check on 12 Oct. | 218 + 40 = 258 |
| `screens/panel/06b-taking-longer.html` | 06b Taking longer | Sample B, 22 seconds into its first check: the hint has changed and Cancel is there. | 274 + 40 = 314 |
| `screens/panel/07-fact-check-applies.html` | 07 Fact-check applies | Sample A after the 13 Oct recheck matched Sample Fact Desk’s rating. | 533 + 40 = 573 |
| `screens/panel/07d-how-this-score-was-built.html` | 07d How this score was built | Details behind 07: Sample A. | 676 + 40 = 716 |
| `screens/panel/08-related-fact-check.html` | 08 Related fact-check, not applied | Sample B on 13 Oct, with a related fact-check from 3 Oct. | 680 + 40 = 720 |
| `screens/panel/09-mostly-machine.html` | 09 Mostly machine | Sample B on 12 Oct, before anyone has voted. | 623 + 40 = 663 |
| `screens/panel/09e-author-record-removed.html` | 09e Author’s record removed | Sample B’s post, had its author asked for the record to be removed (UC-12): scored without it. | 623 + 40 = 663 |
| `screens/panel/09f-how-this-score-was-built.html` | 09f How this score was built | Details behind 09e: the author’s record removed. | 655 + 40 = 695 |
| `screens/panel/10-crowd-has-a-say.html` | 10 Crowd has a say | Sample D on 13 Oct: voters at medium weight, before you vote. | 603 + 40 = 643 |
| `screens/panel/10b-votes-split.html` | 10b Votes split | Sample D earlier on 13 Oct, while its voters disagreed, before you vote. | 603 + 40 = 643 |
| `screens/panel/10c-mostly-crowd.html` | 10c Mostly crowd | Sample D on 14 Oct: voters at high weight, before you vote. | 581 + 40 = 621 |
| `screens/panel/11-pasted-text.html` | 11 Pasted text | Sample B’s wording pasted from a chat on 13 Oct. | 593 + 40 = 633 |
| `screens/panel/11d-how-this-score-was-built.html` | 11d How this score was built | Details behind 11: pasted text. | 673 + 40 = 713 |
| `screens/panel/12-waiting-for-fact-check.html` | 12 Waiting for a fact-check | Sample B on 13 Oct, signed in. | 603 + 40 = 643 |
| `screens/panel/12b-fact-checks-not-searched.html` | 12b Fact-checks not searched yet | Sample B on 13 Oct, signed in, after the search for fact-checks timed out. | 619 + 40 = 659 |
| `screens/panel/12c-rechecks-ended.html` | 12c Rechecks ended | Sample D on 13 Nov: thirty days passed without a fact-check, so the daily rechecks have ended. | 597 + 40 = 637 |
| `screens/panel/13-score-changed.html` | 13 Score changed since last view | Sample B after Sample Fact Desk’s fact-check on 14 Oct. | 609 + 40 = 649 |
| `screens/panel/14-sign-in.html` | 14 Vote, signed out | Sample B on 13 Oct: Real tapped while signed out. | Sheet 210 px, shown in a 700 px window |
| `screens/panel/14b-privacy-notice.html` | 14b Privacy notice | First sign-up on 13 Oct, after choosing Google or email. | Sheet 482 px, shown in a 700 px window |
| `screens/panel/14c-sign-up-email.html` | 14c Sign up with email | Use email chosen, privacy notice agreed. | Sheet 334 px, shown in a 700 px window |
| `screens/panel/14d-verify-email.html` | 14d Verify email | Account created with email, not yet verified. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/14e-sign-in-failed.html` | 14e Sign-in failed | Google sign-in failed. | Sheet 256 px, shown in a 700 px window |
| `screens/panel/14e2-sign-in-cancelled.html` | 14e2 Sign-in cancelled | Variant of 14e: the Google window was closed. Only the act group changes. | 603 + 40 = 643 |
| `screens/panel/14f-sign-in-email.html` | 14f Sign in with email | Sign in chosen on 14c, or Use email on 25c. | Sheet 340 px, shown in a 700 px window |
| `screens/panel/14g-reset-password.html` | 14g Reset password | Forgot password chosen on 14f. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/14h-check-email.html` | 14h Check your email | Send link chosen on 14g. | Sheet 278 px, shown in a 700 px window |
| `screens/panel/15-vote-signed-in.html` | 15 Vote, signed in | Sample B on 13 Oct, before voting, keyboard focus on Real. | 603 + 40 = 643 |
| `screens/panel/16-voted.html` | 16 Voted | Sample B on 13 Oct, after voting Real. | 583 + 40 = 623 |
| `screens/panel/16d-how-this-score-was-built.html` | 16d How this score was built | Details behind 16: Sample B on 13 Oct, after voting. | 655 + 40 = 695 |
| `screens/panel/16e-working-out-the-words.html` | 16e Working out the words | Which words mattered pressed on 16d: the service is being asked, with the progress bar and no estimate (FR-OP-3); the button now reads Hide words. | 695 + 40 = 735 |
| `screens/panel/16f-words-shown.html` | 16f Words shown | The words that mattered, on 16d: two groups, each an ordered list, largest first, with a bar for each word’s relative weight. | 891 + 40 = 931 |
| `screens/panel/16g-words-not-available.html` | 16g Words not available | The service has no word details for this post (status unavailable): one line on 16d, and nothing to press in the section. | 681 + 40 = 721 |
| `screens/panel/16h-words-service-busy.html` | 16h Words, service busy | The service is busy (service_unavailable; rate_limited has its own line): the line and Try again stay inside the section on 16d. | 713 + 40 = 753 |
| `screens/panel/17-cant-vote.html` | 17 Can’t vote | Sample B on 13 Oct, too many votes. | 583 + 40 = 623 |
| `screens/panel/18-score-history.html` | 18 Score history | Sample B, opened from 13 a few minutes after the 14 Oct fact-check. | 490 + 40 = 530 |
| `screens/panel/19-account.html` | 19 Account | Signed in, opened from the menu. | 554 + 40 = 594 |
| `screens/panel/19b-delete-account.html` | 19b Delete account | Delete account tapped on the account page. | Sheet 260 px, shown in a 700 px window |
| `screens/panel/19c-your-votes.html` | 19c Your votes | Opened from Your votes on 19, on 14 Oct: two posts from Needs votes, then Sample B, now 10 after its fact-check. | 600 + 40 = 640 |
| `screens/panel/19c2-your-votes-settled.html` | 19c2 Your votes, settled | Your votes on 20 Nov: six votes, newest first, with each of the five lines on how a vote settled. | 1027 + 40 = 1067 |
| `screens/panel/19c3-no-votes-yet.html` | 19c3 No votes yet | Your votes of the account in 19e, before its first vote: one sentence in place of the list. | 166 + 40 = 206 |
| `screens/panel/19d-data-cleared.html` | 19d Data on this device cleared | Clear data on this device chosen on 19: the scores the panel kept on this computer are gone; still signed in. | 554 + 40 = 594 |
| `screens/panel/19e-new-account.html` | 19e New account | Account just after signing up, on 13 Oct, before the first vote: nothing settled, so Your vote weight says how weight starts and grows. | 576 + 40 = 616 |
| `screens/panel/19f-votes-settled.html` | 19f Votes settled | Account on 20 Nov: 2 of the reader’s votes matched published fact-checks and 1 didn’t, as 19c2 lists them. | 554 + 40 = 594 |
| `screens/panel/20-service-busy.html` | 20 Service busy | Pasted text kept after Check; the service is busy. | 382 + 40 = 422 |
| `screens/panel/20b-rate-limited.html` | 20b Rate-limited | Variant of 20: too many checks in a minute. | 382 + 40 = 422 |
| `screens/panel/20c-check-failed.html` | 20c Check failed | A post that can’t be checked (check_failed): no Try again, and the text stays in the box. | 426 + 40 = 466 |
| `screens/panel/20d-no-connection.html` | 20d No connection | Variant of 20: the request never reached CrowdTrust. | 382 + 40 = 422 |
| `screens/panel/20e-unknown-answer.html` | 20e Unknown answer | Variant of 20: an answer this version of the extension doesn’t know, the fallback for unknown values. | 404 + 40 = 444 |
| `screens/panel/25-menu-signed-out.html` | 25 Menu, signed out | Menu tapped on Sample B’s result on 13 Oct, signed out. | Sheet 321 px, shown in a 700 px window |
| `screens/panel/25b-menu-signed-in.html` | 25b Menu, signed in | Menu tapped on Sample B’s result on 13 Oct, signed in. | Sheet 349 px, shown in a 700 px window |
| `screens/panel/25c-sign-in-from-menu.html` | 25c Sign in from the menu | Sign in chosen on 25. Use email opens 14f. | Sheet 210 px, shown in a 700 px window |
| `screens/panel/25d-report-a-problem.html` | 25d Report a problem | Report a problem chosen in the Menu on 07: Sample A, with Sample Fact Desk’s fact-check. | Sheet 454 px, shown in a 700 px window |
| `screens/panel/25e-report-sent.html` | 25e Report sent | Send report chosen on 25d. | Sheet 158 px, shown in a 700 px window |

Website pages are responsive: one file each, with the wide layout from 720 px. A page fills its window (Pass 7.8): where
the content is shorter than the window, the footer sits at the window’s bottom edge. The heights below are the
content’s; the gallery and the SVG frames draw a page that is shorter than a window in a 1280 × 800 or a 390 × 844 one.

| File | Page | What it shows | Page height at 1280 / 390 px |
|---|---|---|---|
| `screens/web/21-home.html` | 21 Home | The home page, with the example result (Sample B on 13 Oct), which plays its check once. | 946 / 1064 |
| `screens/web/21b-home-couldnt-read.html` | 21b Home, link not read | Check with a link that can’t be read: the link stays in the field, with the message under it. | 980 / 1120 |
| `screens/web/21c-home-checking.html` | 21c Home, checking | Check pressed on 21: the progress bar in place of the box and Check, about 1 second in, until the result page opens. | 946 / 1064 |
| `screens/web/22-result.html` | 22 Result page, pasted text | A result for Sample B’s wording pasted on 13 Oct. | 680 / 833 |
| `screens/web/22b-not-checked.html` | 22b Not checked yet | A result link for a post with no result: never checked, or its record deleted. | 398 / 374 |
| `screens/web/22c-report-a-problem.html` | 22c Report a problem | Report a problem chosen on 22: 25d as a dialog over the result page. | 800 / 844 |
| `screens/web/22d-report-sent.html` | 22d Report sent | Send report chosen on 22c. | 800 / 844 |
| `screens/web/22e-how-this-score-was-built.html` | 22e How this score was built | How this score was built chosen on 22: 11d as a dialog over the result page. | 800 / 844 |
| `screens/web/22f-score-history.html` | 22f Score history | Score history chosen on 22: 18 as a dialog, with this result’s one entry. | 800 / 844 |
| `screens/web/22g-long-text.html` | 22g Result page, long text | A longer text pasted (four paragraphs, 1,272 characters): eight lines, then Show all. | 840 / 993 |
| `screens/web/22h-long-text-shown.html` | 22h Result page, long text shown | Show all chosen on 22g: the whole text, with Show less under it. | 1126 / 1543 |
| `screens/web/22i-working-out-the-words.html` | 22i Working out the words | Which words mattered pressed on 22e: the service is being asked, with the progress bar and no estimate (FR-OP-3); the button now reads Hide words. | 800 / 844 |
| `screens/web/22j-words-shown.html` | 22j Words shown | The words that mattered, on 22e: two groups, each an ordered list, largest first, with a bar for each word’s relative weight. | 800 / 844 |
| `screens/web/22k-words-not-available.html` | 22k Words not available | The service has no word details for this post (status unavailable): one line on 22e, and nothing to press in the section. | 800 / 844 |
| `screens/web/22l-words-service-busy.html` | 22l Words, service busy | The service is busy (service_unavailable; rate_limited has its own line): the line and Try again stay inside the section on 22e. | 800 / 844 |
| `screens/web/23-how-it-works.html` | 23 How it works | How the score works, its limits, the record on Ethereum and your data. | 2727 / 3416 |
| `screens/web/24-needs-votes.html` | 24 Needs votes | Posts with few votes so far; signed in. | 643 / 897 |
| `screens/web/26-account.html` | 26 Account | Signed in, opened from the Account button in the header: your votes, sign out and delete account. | 968 / 1248 |
| `screens/web/26b-delete-account.html` | 26b Delete account | Delete account clicked on 26: the same question as 19b. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/26c-new-account.html` | 26c New account | 19e and 19c3 on the website: the account before its first vote, with Your votes empty. | 732 / 864 |
| `screens/web/26d-votes-settled.html` | 26d Votes settled | 19f and 19c2 on the website: the reader on 20 Nov, with the block and the six votes. | 1187 / 1659 |
| `screens/web/27-sign-in.html` | 27 Sign in | Sign in clicked in the header, signed out: 25c’s choice, as a dialog over the page. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/27b-sign-in-email.html` | 27b Sign in with email | Use email chosen on 27: 14f’s sheet, as a dialog. | Dialog, shown in a 1280 × 800 and a 390 × 844 window |
| `screens/web/27c-privacy-notice.html` | 27c Privacy notice | First sign-up on the website, after choosing Google or email on 27: 14b as a dialog. | 800 / 844 |
| `screens/web/27d-sign-up-email.html` | 27d Create an account | Create an account chosen on 27b, privacy notice agreed: 14c as a dialog. | 800 / 844 |
| `screens/web/27e-verify-email.html` | 27e Verify your email | Account created on 27d, not yet verified: 14d as a dialog. No vote is waiting here. | 800 / 844 |
| `screens/web/27f-reset-password.html` | 27f Reset your password | Forgot password chosen on 27b: 14g as a dialog. | 800 / 844 |
| `screens/web/27g-check-email.html` | 27g Check your email | Send link chosen on 27f: 14h as a dialog. | 800 / 844 |
| `screens/web/28-new-password.html` | 28 Choose a new password | Opened from the link that 14h sends. | 484 / 460 |
| `screens/web/28b-password-saved.html` | 28b Password saved | Save password clicked on 28. | 372 / 374 |
| `screens/web/28c-link-expired.html` | 28c Link no longer works | The link from 14h opened after it expired or was used. | 444 / 374 |
| `screens/web/29-email-verified.html` | 29 Email verified | The verification link from 14d opened. | 366 / 366 |
| `screens/web/29b-verification-link-expired.html` | 29b Verification link no longer works | The link from 14d opened after it expired or was used. | 436 / 390 |
| `screens/web/30-privacy.html` | 30 Privacy | The privacy policy: what is kept, for how long, how to delete it, authors, the record on Ethereum. | 1952 / 2692 |

At 360 px every default panel state fits 700 px, apart from the bottom padding of two: 05b (711 px), which also carries
the Checked anyway line, and 08 (720 px), which also carries a related fact-check. In both the last line, the vote, ends
inside the window, at 691 and 700 px; only the 20 px of padding under it is below the fold. At 320 px, the narrowest
side panel, these default states go over: 05b (729 px), 08 (778 px), 13 (705 px). 08 was accepted over 700 at 320 px in
Pass 6; in 13 the last line ends inside the window. The details pages (07d, 09f, 11d, 16d) are opened on demand, are not
default states, and scroll. Since Pass 7.9, with the line for Which words mattered, they are 716, 695, 713 and 695 px at
360 px, where the last line of each still ends inside the window, and 770, 713, 713 and 713 px at 320 px; with the
section open they are longer (16e to 16h). Your votes grows with the reader’s votes (Pass 7.10): with three (19c) it is
640 px at both widths; with six (19c2), 1,067 px at 360 px, so it scrolls, as any long list does. Account is 594 px with
its block (19, 19f) and 616 px with the new account’s longer sentence (19e). In 14b at 320 px the sheet covers the
number but leaves the post visible.

Notes on particular files:

- 02 is an illustration: a simplified post on X with the context menu item, the toolbar icon in its four looks, and the
  panel opening into 03.
- 15 shows keyboard focus on Real with a `data-ct-demo-focus` attribute and a one-line style in that file only. In use,
  the same outline comes from `:focus-visible`.
- 14e2 is the 14e variant where the Google window was closed; only the act group changes.
- 20b is the 20 variant for too many checks in a minute, the limit’s window, so it says Try again in a minute.
- 05b is the result any post gets, with one line added under the heading.
- 14h doesn't say whether an account uses the email, so it can't be used to find out who has an account.
- 26b, 27 to 27g and 22c to 22f are drawn in a window, like a panel sheet: the dialog sits in the middle of a 1280 × 800
  window and at the bottom of a 390 × 844 one, over the page.
- 28 is where the link from 14h lands. Its page is shorter than a window, like 22b, 28b, 28c, 29 and 29b: the footer sits at
  the window’s bottom edge (Pass 7.8), and the frames draw the page in its window.
- 01b and 01c: the box is checked before anything is sent, so the API never gets an empty or oversized request
  (`invalid_request` shouldn't occur, table 4.5). What was pasted stays in the box. The website's home box shows the same two
  messages under it, as 21b does for a link it can't read.
- 04b: X didn't answer in time, which says nothing about the post. The link stays in the box, so Check tries again. On the
  website the home box says the same under the link.
- 04, 04c and 04d: the reason a post can’t be read decides what is offered. Deleted or not found (04): the text can be
  pasted instead. Private (04c): no paste box and no word about pasting, because only public posts are read (NFR-PR-3)
  and the box would invite pasting what its author kept private; Check another post opens 01. A reason this version
  doesn’t know is treated as private: 04c’s layout under the title Couldn’t read this post. A link CrowdTrust doesn’t
  open (04d, `unsupported_link`, Pass 7.8.1): a short link such as t.co, which isn’t followed, or a link to another
  site. Nothing was read, so the box stays, with the link in it, under Paste the post’s own link, or its text. On the
  website the home says the same under the box (21b); for a private post, “This post is private. CrowdTrust reads public
  posts only.”; for a link it doesn’t open, “Can’t use this link. CrowdTrust reads links to posts on X. Paste the post’s
  own link, or its text.”
- 06b: 06 past 20 seconds. The bar holds at 90%, the hint reads Taking longer than usual, and Cancel returns to the box
  with its text. The website’s 21c does the same inside its card.
- 09e: the author’s record was removed at the author’s request (UC-12). The row stays, so the reader sees that a factor is
  missing, with “removed” where a weight would be and 0 for its points; the post is scored as pasted text is, from the
  reference value. Its details page is 09f (Pass 7.8.1): the row reads “removed”, with “Removed at the author’s request,
  so it isn’t scored.”
- 12c: thirty days after the first check no fact-check has been found, so the daily rechecks have ended. Only the status
  line changes: voting stays open, because it closes only when a fact-check applies (FR-CR-3).
- 20d and 20e: 20 with another reason. 20d, the request never reached CrowdTrust; 20e, the answer has a status this
  version doesn’t know. The text stays in the box with Try again. Unknown values never break a result: an unknown status
  gives 20e; an unknown reason for an unreadable post is treated as private; an unknown detail (a weight level, a cause in
  the history) is left out, and its line reads without it.
- 20c: a post that can’t be checked (`check_failed`; redrawn in Pass 7.8.1). After three failed checks of one post under
  one model version the answer stands until the model changes, so there is no Try again: the alert says the service is
  working and trying again won’t help, and the button is Check another post, which empties the box. The text stays
  until then. Once it is changed it is another post: the alert goes and the button is Check again, as in 01. After a
  link or a right-click there is no text to change, and the alert ends at “won’t help.” The website’s home says the same
  under its box.
- The line under every paste box, “Paste public posts only. Pasted text is stored with its result.”, is new in Pass 7.8.
  The box is described by it, so screen readers hear it with the box’s name. Where it needs two rows it breaks between
  its two sentences. An alert’s last row never holds one word alone, as a status line’s never does.
- 14b, 27c and 30 say where the data is stored (section 4.1.7 of the report; Pass 7.8.1). Sign-in is run by Google in
  the United States: Firebase Authentication, which keeps the email address, the password in hashed form and the Google
  account’s name and photo, runs only from US data centres (Firebase, Privacy and Security in Firebase, read on 14 Nov
  2026). Everything else, the database and the request logs with their IP addresses, is in Singapore. The notice says so
  in two sentences, in a paragraph of its own above the one about votes; 30 also names what sign-in keeps and excepts
  the record on Ethereum, which is public. The wording follows the report and is subject to its compliance check
  (milestone 003).
- 10b: before you vote, Voters says why its weight is low, divided, and not by how much (FR-VT-5). The details page would say
  “Low weight: the votes so far are divided.”
- 10c: votes now make up at least half the score (3.6, initial threshold 50%), so Voters says high weight; before you vote
  it still gives only the level (FR-VT-5). Author’s record and Post text add up to +1, so the score, 72, shows which way
  the crowd leans, though not by how much: the leak that 3.2.2 accepts, at its largest here. After you vote, Voters reads
  60% weight and +21 (Trust Index = 0.4 × 51 + 0.6 × 86, with 86% of the weighted votes Real). Nothing marks high weight as
  better than the others: the same muted words, in the same place.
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
- 21 and 21b: the Pass 7.1 home, as in Pass 7.6. The example is Sample B’s result on 13 Oct. On 21 it plays its check
  once (see Motion); 21b, 21c and the dialogs over the home are drawings of a later moment, so their example is at rest,
  and its marker glides when it comes into view.
- 21c: the website’s checking state. Checking this post… and the progress bar (the panel’s 03) take the place of the box
  and Check inside the white card, which keeps the 188 px it has with them, so the page under it doesn’t move. The same
  hints at 3 and 20 s; the page then opens 22. The box’s text is kept, so Cancel returns to it.
- 22c and 22d: the result page’s Report a problem opens 25d’s sheet as a dialog, with the fact-check choice only when the
  result shows a fact-check; 22 shows none, so 22c draws two choices. Send report gives 22d.
- 22e and 22f: on the website How this score was built and Score history open as dialogs over the result page, with the
  panel’s pages 11d and 18 inside: the same ledger and the same list, without the app bar and the post, which the page
  behind them already shows. 22f lists this result’s one entry (first checked on 13 Oct, on chain); with more changes the
  list grows as 18’s does, newest first. Its How it works opens 23 at The record on Ethereum. Close, Escape and a click
  on the scrim close a dialog, and focus returns to the link that opened it.
- 22g and 22h: a long text on the result page. The text keeps its line breaks. A text of twelve lines or more shows its
  first eight, with Show all under it; Show less puts the eight back and keeps the button in view. A text of up to eleven
  lines is left whole, so nothing is cut for the sake of a line or two: a 280-character post is whole from 320 to
  1920 px. The sample is the first four paragraphs of 01c’s article. Every result page has the button, hidden while the
  text is whole (22).
- Which words mattered (Pass 7.9 and 7.9.1; FR-OP-3, optional): the button on 07d, 09f, 11d, 16d and 22e, and its
  section in 16e to 16h and 22i to 22l.
  - The button is a text button in the look of Show all, a line of underlined text, 40 px high. It is a disclosure:
    `aria-expanded`, and `aria-controls` naming the section. Its label follows the section and nothing else (Pass
    7.9.1): open, in any of the four states, it reads Hide words; closed, Which words mattered.
  - Hide words closes the section in every state, and nothing is kept. Opening it again asks the service again: the
    section starts from its line and the bar each time, also after words were shown. In a screen file no service
    answers, so a section that is opened stays on the line and the bar; 16f to 16h show the answers.
  - On the closed pages the section is in the page, `hidden` and empty. Every page that has the button also has a
    `template` after the section with the asking state, which the script puts in the section each time it opens.
  - Working (16e, 22i): the line is `role="status"`, and it names the bar. The bar is the progress bar with no hint and
    no Cancel: it fills over the typical 10 s and holds at 90%. That time is a placeholder; set `data-ct-typical` on
    the bar once the request has been timed. 16e and 22i are drawn at 4 s. With reduced motion the bar is redrawn once
    a second and doesn’t move in between, as every progress bar here (see Motion); the still frames don’t move at all.
  - Shown (16f, 22j): each group is a label and an ordered list (Pass 7.9.1), so a screen reader gives each word its
    place, which is the rank the hidden bars show. A row is the word, in body text, then its bar. The bars of both
    groups start on one line, and 120 px is a weight of 1, so a weight of 0.76 is 91 px; the shortest bar is 2 px. A
    word longer than its 112 px column breaks onto a second line. The service sends at most five words a group; a
    group with none is left out, label and all. The sample is illustration only: council, confirmed and today read
    more like true posts, all and free more like false ones, and the widths are made up.
  - Not available (16g, 22k): one line, and Hide words over it.
  - Busy or rate-limited (16h, 22l): the line, then Try again, a text button like the first. 16h and 22l draw the busy
    line; for `rate_limited` the line is “Too many checks in a short time. Try again in a minute.” (`components.html`
    shows both). Try again asks the service again: the section goes back to its line and the bar, and focus moves to
    the button over the section, because Try again has gone. A request that never reaches the service has no line of
    its own yet.
  - Widths and heights. The panel’s pages were checked at 360 and at 320 px. The closed line adds 32 px to a details
    page (see above); 16e to 16h are 735, 931, 721 and 753 px at 360 px with Chrome’s header, and 753, 949, 739 and
    789 px at 320 px. On the website the dialog grows with the section; in 22j at 1280 × 800 it reaches the window’s
    limit and scrolls 43 px inside itself, as any sheet taller than its window does.
- Your vote weight and how each vote settled (Pass 7.10): the block on 19, 19b, 19d, 19e and 19f, and on the website’s
  26, 26b, 26c and 26d; the line under each vote in 19c, 19c2, 26, 26b and 26d; the list before the first vote in 19c3
  and 26c.
  - The block, `ct-weight`, is a `section` named by its title, Your vote weight (an `h2` in the label style), on the
    canvas grey with the usual radius, between Signed in with email and the links. Its sentence is body text in tabular
    figures. How your vote is weighted is its link, on a line of its own and 24 px high, and still opens How it works
    at Three kinds of evidence (from the panel in a new tab).
  - Which sentence. While none of the account’s votes has been settled (FR-VT-3: r = s = 0, however old the account),
    the new account’s. After that, the counts of its settled votes: how many matched, None when none did, then how many
    didn’t when any did, singular for one. Votes that are waiting, not counted or without a fact-check are in neither
    count. The counts are never the weight itself, which has no number anywhere.
  - The line, `ct-needs__settle`, is the row’s last, with the modifier of its kind: `--waiting`, `--matched`,
    `--not-matched`, `--not-counted` or `--no-fact-check`. Icon and words, 13 px, with a full stop like You voted above
    it. Matched and Didn’t match are in ink, the other three in grey (6.3:1 on paper). In the panel, and on the website
    below 720 px, it is a line of its own across the row; on the website from 720 px it stands under You voted, in a
    middle column of 216 px, so that the lines start in one place down the list.
  - What the kinds mean, as the system design has it (`votes.settled` and `before_verdict`, section 4.2.2, and the
    post’s daily rechecks). Waiting: no fact-check yet, and the rechecks still run. Matched, Didn’t match: the vote was
    cast before the fact-check was published (`published_at`, the ClaimReview’s reviewDate) and has been settled by it.
    Not counted: a fact-check applies, but the vote wasn’t cast before it was published, so it doesn’t settle (FR-CR-5;
    with a reviewDate that has a date only, no vote of that day counts, and without a date no voter is settled). No
    fact-check found: thirty days of rechecks ended without one. A corrected fact-check takes its settlement back
    (4.2.5), and the line becomes what the vote then is.
  - The service’s names are placeholders: `GET /me/votes` gives each vote its kind, and `GET /me` the two counts beside
    `is_new_account`. Still to settle with the Crowd and Reputation Lead: whether a rating in the middle of the table
    (50, Mixture) settles votes at all; until then such a vote would show Not counted.
  - 19c3 and 26c: before the first vote the list gives way to one sentence, “You haven’t voted on a post yet. Posts you
    vote on appear here, newest first.”, and Only you see this list. stays under it.
- 27c to 27g: the panel’s sheets 14b, 14c, 14d, 14g and 14h as dialogs over the home, reached from 27b (Create an account,
  Forgot password). 27e’s meta line differs from 14d’s: no vote is waiting on the website’s Sign in.
- 29 and 29b: the page the verification link opens, if Firebase’s action link is pointed at the website; otherwise
  Firebase’s own page shows. Neither has a button, because the next step is in the side panel (I’ve verified it, or Resend
  the link in 14d). 29b also covers a link opened twice.
- 30: the privacy policy. Its facts come from the system design: what is kept (NFR-PR-1), IP addresses for 30 days
  (NFR-PR-2), only public posts and only on request (NFR-PR-3), an author’s record on request (NFR-PR-4, UC-12), everything
  deleted at the project’s end (NFR-PR-5), the record on Ethereum (NFR-PR-6, NFR-PR-7), logs without personal data (4.1.7)
  and table 4.4’s retention. It gives no contact address (the team’s decision, Pass 7.8): its last section, Requests, sends
  an author’s request and a wrong result through Report a problem, and says the team doesn’t reply, because a report
  carries no address to answer. It no longer invites questions about your data; the page lists what is kept, and Account
  shows your email address and your votes. If the service is opened to the public, check whether the policy has to name who
  runs it and how to reach them. “from backups shortly after” stands for the backup retention period, which Chapter 4
  leaves to be confirmed.

## Screens by use case

The screens in the order of the use cases in the system design (table 3.12), UC-01 to UC-16. Each screen is listed once,
where it first comes up.

**UC-01 Check a post.** Right-click a post on X and choose Check with CrowdTrust (02): the panel opens on 03, checking,
then 06 from about 3 seconds (06b past 20 seconds), then the result, 09 (Sample B on 12 Oct: 48, Uncertain, no votes
yet). The toolbar icon with no post open gives 01, the paste box, where Enter does what Check does; Check with nothing
in it gives 01b, with over 5,000 characters 01c. A private post gives 04c, which has no paste box; a link CrowdTrust
doesn’t open gives 04d; a deleted post gives 04, and 04b when X didn't respond; in both the text can be pasted instead.
When CrowdTrust is busy (20) or too many checks were made in a minute (20b), the text stays in the box with Try again;
so it does without a connection (20d) and for an answer this version doesn’t know (20e). A post that can’t be checked
gives 20c, which offers Check another post and no Try again. Fact-checks: 12, none yet, rechecked daily; 12b, not
searched yet; 12c, none found in thirty days, so the rechecks have ended; 08, a fact-check of a different claim that
doesn't change the score; 07, a fact-check applies (Sample A, “False”, 10); 13, the score changed since the reader last
looked (Sample B on 14 Oct, from 51 to 10). Check another post is the + in the post header, and the first item in the
Menu. On the website the home (21) does the same: Check, or Enter in the box, gives 21c while the check runs and then
the result page (22), or 21b when a link can't be read; a result link with no result gives 22b.

**UC-02 Check anyway.** 05 says a post makes no checkable claim; Check anyway gives 05b, a normal result marked
“Checked anyway.”

**UC-03 Check pasted text.** The result for pasted text, 11, has no Author's record row. On the website, 22; a long
text shows its first eight lines with Show all (22g, 22h).

**UC-04 See how the score was built.** Every result has the Trust Index, its band, the band's definition and What moved it
from 50, and ends with Was this explanation helpful? (FR-CL-7). How this score was built opens the details: 16d, 07d,
11d and 09f; on the website they open as a dialog over the result page (22e). In the details, Which words mattered
shows on request which words of the text read more like true posts or more like false ones (FR-OP-3, optional: 16e to
16h; 22i to 22l on the website). How it works (23) explains the number, the bands, the evidence and its limits.

**UC-05 See the score history.** Score history (18) lists every change, newest first, with its cause. On the
website it is a dialog over the result page (22f), with the same list.

**UC-06 Sign in or sign up.** Voting signed out (14) opens Sign in to vote: Continue with Google or Use email. A first
sign-up shows the privacy notice (14b); with email, 14c makes the account and 14d asks to verify it. Google can fail (14e)
or be cancelled (14e2). An account made with email signs in on 14f; Forgot password opens 14g, then 14h, and the link in
the email opens 28 on the website, then 28b, or 28c when the link is old. The verification link in 14d’s email opens 29, or
29b when it is old. From the Menu (25), Sign in opens 25c. On the website, Sign in in the header opens 27, then 27b; Create
an account gives 27c (the privacy notice), 27d and 27e; Forgot password gives 27f and 27g.

**UC-07 Vote.** 10 shows voters at medium weight before you vote, 10c at high weight, 10b voters divided. Signed in: 15, about to vote
(keyboard focus on Real); 16, voted, with the vote's weight; 16d, the details. 17: too many votes, try again later. On the
website, Needs votes (24) lists posts with few votes, fewest first; Vote opens that post's result page, laid out as 22.

**UC-08 Manage the account.** The Menu, signed in (25b), opens Account (19). Its first block, Your vote weight, says how
many of the reader’s votes matched published fact-checks (19, 19f), or, for a new account, how weight starts and grows
(19e); its link, How your vote is weighted, opens How it works at Three kinds of evidence, in a new tab. Then Your votes
(19c, 19c2), where each vote says how it settled and a row opens that post's result (Sample B's opens 13); before the
first vote, one sentence (19c3); Sign out, with a note for shared computers; Clear data on this device (19d when done);
Delete account (19b). On the website, signed in, the Account button opens 26 (26c for a new account, 26d later), where
Delete account opens 26b.

**UC-09 Recheck fact-checks daily.** No screen of its own: its results show as Rechecked daily (12), Trying again tomorrow
(12b) and the change in 13.

**UC-10 Record scores on Ethereum.** Score history (18) marks each change On chain, with View record on Sepolia Etherscan,
or Pending; the details screens end “Recorded on Ethereum on …”.

**UC-11 Deploy a model update** and **UC-12 Delete an author's record** are for administrators and have no screens. After
UC-12 a post's old result link gives 22b, and a new check of the author’s post shows 09e, with 09f behind it.

**UC-13 Check the record on chain.** View record (18, 07d, 09f, 11d, 16d; 22e and 22f on the website) opens the
transaction on Sepolia Etherscan in a new tab; How it works (23) explains what is recorded and how to compare it.

**UC-14 Monitor the service.** For administrators; Report a problem (25d, 25e; 22c and 22d on the website) feeds it with
wrong fact-check matches and broken links (FR-CL-8).

**UC-15 Delete data when it expires** and **UC-16 Run the crowd simulation** have no screens; the privacy notice (14b), How
it works (23) and the privacy policy (30) say IP addresses are kept for 30 days, and 30 says what else is kept and for how long.

Not designed yet: the details pages of 10b, 10c, 12b and 12c; the results of the other sample posts that the rows of
Your votes and the Vote links open; and Sign in to vote over the result page, which is 27’s dialog over 22 with 14’s copy.

## Sample data

Everything on the screens is sample data and should be replaced with live data: handles, post text, dates, scores, the
values and weights in What moved it from 50, the words and their bars in Which words mattered, voter shares, the
fact-check publisher (Sample Fact Desk), claims and ratings, the email address `sample.reader@example.com`, the Sepolia
Etherscan link (a made-up transaction), the chart on How it works (marked there as illustrative until the test results
are in), the posts listed on Needs votes and the reader's votes in Your votes.

### One post, one timeline

Sample B is the city-buses post: “From next month all city buses will be free on weekends, the council confirmed today.”
by `@sample_city_news`, posted on 12 Oct 2026.

| Date | What happens | Trust Index | Screens |
|---|---|---|---|
| 12 Oct 2026 | First checked, no votes yet | 48 | 02, 03, 06 (and 06b), 09 (and 09e with its details 09f, the same check had the author’s record been removed); history entry “First checked”, on chain |
| 13 Oct 2026 | Votes arrive: Voters +3 at 7% weight. The reader signs up and votes Real. | 51 | 08, 12 (and 12b, when the search for fact-checks timed out), 14 to 17 with 14b to 14h, 16d (recorded on Ethereum on 13 Oct 2026) with its word details 16e to 16h, the menu (25 to 25c), the home’s example (21 to 21c, 27 to 27g), Needs votes (24); history entry “Voters”, on chain |
| 14 Oct 2026 | Sample Fact Desk rates it “False” | 10 | 13, 18 (the history entry is Pending, because fact-check changes are recorded within about 15 minutes); Account and Your votes (19 to 19d, 26, 26b) |

Fact-checks are looked up daily for 30 days after the first check, so 16d reads “Rechecked daily until 11 Nov 2026.”
Only 13, 18, Account and Your votes (19 to 19d, 26, 26b) come after the fact-check on 14 Oct. Sample D's 10c is also
dated 14 Oct and its 12c 13 Nov; 19f, 19c2 and 26d are dated 20 Nov (Pass 7.10). Every other state is dated 12 or 13 Oct.

### The other samples

| Sample | Post | Story | Screens |
|---|---|---|---|
| A | `@sample_health_tips`, 12 Oct 2026: “Drinking warm lemon water every morning cures type 2 diabetes. Doctors won’t tell you this.” | First checked 12 Oct: model score 24, voters −3, so 21. The daily recheck on 13 Oct matched Sample Fact Desk’s 28 Sep 2026 rating “False”, so 10. Recorded on Ethereum on 13 Oct 2026. | 07, 07d; Report a problem over it (25d, 25e) |
| Pasted text | Sample B’s wording, pasted from a chat on 13 Oct 2026 | 54: Post text +4, no votes yet, no author to score. Recorded on 13 Oct 2026; rechecked daily until 12 Nov 2026. | 11, 11d, 22, 22c to 22l |
| D | `@sample_ferry_news`, 13 Oct 2026: “The harbour ferry will run every 15 minutes from Monday, the operator says.” | 57: Author’s record +3, Post text −2, voters at medium weight (shown after you vote). Earlier that day, while its voters were divided, 51 (10b). On 14 Oct, with more votes and most of them Real, voters reach high weight and it is 72, Real (10c). By 13 Nov no fact-check has been found, and its daily rechecks have ended (12c). Its own post, so B’s timeline stays whole. Its link, pasted while X wasn’t responding, gives 04b. | 10, 10b, 10c, 12c, 04b |
| C | `@sample_reader`, 13 Oct 2026: a personal update | No checkable claim, so no score (05). After Check anyway: 52, Author’s record 0, Post text +2, no votes yet (05b). | 05, 05b |

The related fact-check in 08 (Sample Fact Desk, 3 Oct 2026, “Mostly false”, about free buses for students) is about a
different claim and doesn't change the score. The website's Needs votes list adds three more sample posts (44, 62, 38).
The article pasted in 01c is a made-up council story about Sample B's claim, 5,196 characters long. Its first four
paragraphs, 1,272 characters, are the long text of 22g and 22h, which keep 22’s result.

Your votes (19c, 26, 26b) is seen after the fact-check. The reader signed up on 13 Oct to vote Real on Sample B, and on
14 Oct voted on two posts that Needs votes listed on 13 Oct: Real on `@sample_weather_desk` (44) and Fake on
`@sample_transit_watch` (62). Newest first, so Sample B, now 10 and Fake, comes last.

How each vote settled (Pass 7.10). On 14 Oct Sample B’s vote, cast the day before its fact-check, didn’t match it, and
the two votes of 14 Oct are waiting: so Account reads “None of your votes matched a published fact-check; 1 didn’t.”
(19, 19b, 19d, 26, 26b). 19e, 19c3 and 26c are the account on 13 Oct, just after signing up and before the vote on
Sample B. By 20 Nov (19f, 19c2, 26d) Sample Fact Desk has rated the weather post “True” (90) and the tram post “False”
(10), both after the reader’s votes, so both matched. The reader voted Real on Sample D on 15 Oct, and its rechecks ended
on 12 Nov without a fact-check (12c): No fact-check found. On 5 Nov the reader voted Fake on `@sample_campus_news` (38
in Needs votes) on the day a “False” rating of it was published; that rating has a date only, so no vote of its day
counts: Not counted, though the vote agreed with it. On 18 Nov the reader voted Real on a new post,
`@sample_parks_news`, “The botanic garden will charge an entry fee from January, the city council says.”, first checked
on 17 Nov at 58: Waiting. So 2 matched and 1 didn’t.

### Rules the samples follow

- Bands: Fake 0 to 29, Uncertain 30 to 69, Real 70 to 100.
- The line under the number, without a fact-check: the band's definition, as How it works gives it. While no one has
  voted, a muted line follows: how often posts scored near that number turned out true, rounded to the nearest 10
  (“About half” near 50). The score without its fact-check is given with its band word, as in “Without the
  fact-check, it would be 51 (Uncertain).” (Pass 7.8: the seven finer words are gone, so there is one set of words.)
- What moved it from 50: at most three rows on one zero line, 4 px per point, scaled down when a value is above 10 so the
  longest bar is 40 px. Before you vote, Voters shows only its weight level, by the share of the score that comes from
  votes: low weight under 20%, medium weight from 20 to 49%, high weight from 50% (the initial thresholds in 3.6); or
  divided when its votes disagree.
- A fact-check sets the score, and a “False” rating gives 10 (decision D4), a “True” one 90 (the rating table, FR-FC-3);
  the score without it stays in the details. Once a fact-check applies, voting is closed.
- The rows are the factors’ exact contributions (Shapley values over the factors), computed with the score, so a result
  never arrives without them (Pass 7.8). A factor that is absent takes its reference value: no author’s record, as for
  pasted text and for a removed record; a neutral text. If those reference values don’t give exactly 50, the difference
  gets a row of its own, as section 3.6 of the system design has it; that row isn’t drawn yet.
- Whole numbers that add up (Pass 7.8). The model score and the final score are rounded separately; Voters is the
  difference of the two rounded numbers; the model score’s distance from 50 is shared between Author’s record and Post
  text by largest remainder. So every row, the Model score line, Without the fact-check and the Trust Index agree, as in
  16d (50 − 6 + 4 = 48, + 3 = 51) and 07d (50 − 14 − 12 = 24, − 3 = 21).
- Word details (Pass 7.9): at most five words a group, in an ordered list, largest first. A bar is a word’s weight
  relative to the largest weight in the answer, from 0 to 1; it is never a number of points, and the bars don’t add up
  to the Post text row.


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
- Runs when a new result renders, not when the panel regains focus. A strip further down a page, marked
  `data-ct-glide="view"`, glides once, when it comes into view (Pass 7.8: the home’s example in 21b, 21c and under the
  dialogs), so its glide isn’t over before anyone sees it.

**Progress bar** (`CT.progress`)

- Fills with elapsed time over the typical 10 s (`--ct-progress-typical`), and holds at 90% (`--ct-progress-cap`) until
  `finish()` fills it.
- After 3 s the hint reads “Usually about 10 seconds” (`--ct-progress-hint-after`). After 20 s it reads “Taking longer than
  usual” and Cancel appears (`--ct-progress-slow-after`). No steps, no spinner.
- 03 is drawn at 1 s, 06 at 4 s. `components.html` has a live bar and the 20 s state.
- `finish()` and `stop()` cancel the bar’s own timer and no other (fixed in Pass 7.8).
- Which words mattered (Pass 7.9) uses the same bar while the service works, with no hint and no Cancel: the line above
  it says what is happening. Its section opens and closes at once; nothing slides or fades. The reduced-motion rule
  below holds for this bar as for the others (16e, 22i).

**Reduced motion** (`prefers-reduced-motion: reduce`): the marker is placed on the score at once, and the bar updates
once a second instead of every frame.

`js/ct.js` keeps its own copy of these numbers (`GLIDE` and `PROGRESS` at the top); keep them in step with `tokens.css`.

### The home: one moment, in the example (Pass 7.8)

The home adds no third motion. It is a page of still things, with the system’s two motions used once, in one place: the
Example result card plays its check.

- *What plays.* The card’s right half shows Checking this post… over a bar that fills as a 2.4 s check would
  (`CT.progress(bar, {typical: 2400})`), with `finish()` at 2.2 s; at 2.4 s the result is there and its marker glides
  (`CT.glide`). The change is a cut, not a fade. It plays once each time the page is opened: no loop, and no Replay
  control, because a decoration doesn’t get a button; reloading the page plays it again.
- *Nothing else moves.* The result and the checking block share one grid cell (`ct-example__stack`), so the card keeps
  its size, the page keeps its height, and Try this example stays where it is and can be pressed throughout. The paste
  box above is never held up.
- *When it starts.* When half of the line Checking this post… is in view (an IntersectionObserver on that line), so it
  is never seen standing at 0% in a window that cuts the card. In a 768 px laptop’s window the top of the card is in the
  first screen, and the bar runs there; in a shorter window it waits until the card is scrolled to.
- *No flash of the result.* The line in the head of 21 adds class `ct-replay` to `<html>` before the first paint, and
  `ct.js` takes over when it loads (it marks `<html>` with `data-ct-replay-on`). If it hasn’t after 3 s, the line takes
  the class off again and the result shows. Without scripts, or with reduced motion, the result is simply there.
- *Screen readers.* The checking block is `aria-hidden`. The result is only made invisible (`opacity: 0`), so it is in
  the accessibility tree all along, and nothing is announced.
- *Only 21.* 21b, 21c and the dialogs over the home are drawings of a later moment: their example is at rest, and its
  marker glides when it comes into view (`data-ct-glide="view"`).
- *Turning it off.* Remove the line in the head of 21. The page is then Pass 7.6’s home, pixel for pixel.

**Also worth getting right**

- *The paste box.* 104 px tall; Enter does what Check does and Shift+Enter starts a new line (see Accessibility). Check
  with nothing in it gives 01b’s line under the box, “Nothing to check yet. Paste a link to a post, or the text itself.”,
  and leaves focus in the box; over 5,000 characters gives 01c’s. A link that can’t be read gives 21b: the link stays,
  the message under the box. While a check runs (21c) the progress bar takes the place of the box and Check in the same
  white card, and the text is kept in memory, so Cancel (after 20 s) and a failure both return to the box as it was; the
  result opens 22, a page change with no transition.
- *Focus and hover as everywhere else.* The 2 px ink focus ring on every control; buttons change colour on hover
  (`ct-color-brand-hover`), links are underlined, nothing scales or lifts. Tab order: header, box, Check, Try this
  example, footer. Sign in opens 27 as a dialog: focus moves into it, Escape closes it, focus returns to Sign in.
- *No layout shift.* Preload the three Fira Sans files. Nothing on the page changes size after it is drawn: not the
  example while it plays, and not the card in 21c.

**Stays out**: fades or slides on scroll, parallax, a sticky header or a sticky Check, a count-up on 51, a typing effect
in the box, a replay that loops, a video or GIF of the product, a shimmer while anything loads, a hover scale on buttons
and page transitions. Each would say “look” where the page is meant to say “here it is”.

The panel’s sheets and the website’s dialogs appear in place, as they do today. If the front end wants one entrance in
the system, a sheet rising 200 ms or less with `ease-out` and no scrim fade is the one defensible place for it, and it
would be the one addition to the rule; the home itself needs nothing.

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
- Enter in a paste box does what Check does, and Shift+Enter starts a new line (Pass 7.8); Enter while an input method is
  composing is left to it. The box says so to screen readers in a visually hidden line it is described by (“Press Enter
  to check. Shift and Enter starts a new line.”), and asks touch keyboards for a Go key (`enterkeyhint="go"`). Other
  multi-line fields, such as the details in Report a problem, keep Enter for a new line. The box is also described by
  the visible line under it, which says what is stored.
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
  Delete account (26b), Sign in and its sheets (27 to 27g), Report a problem (22c, 22d), How this score was built (22e) and
  Score history (22f) work the same way.
- The menu is a sheet named Menu with a list of links. The Menu button has `aria-haspopup="dialog"` and `aria-expanded`,
  `"true"` while the menu is open (25, 25b). In 26 the Account button in the header has `aria-current="page"`.
- Progress: the bar is `role="progressbar"` with `aria-valuenow`. The hint is a `role="status"` region that stays in the
  page while empty, so screen readers announce it once when it appears and once when it changes. `ct.js` only touches the
  page when a value changes. 19d's line is `role="status"` too.
- Reduced motion is honoured as above.
- Dates are `<time datetime>`. The post text is clamped to two lines in the panel but stays whole in the page, so screen
  readers read all of it. The same goes for the rows of Needs votes and Your votes.
- A long text on the result page (22g) is cut for the eye only: all of it stays in the page, so screen readers read it
  whether or not Show all was pressed. Show all is a button with `aria-expanded` and `aria-controls`, hidden while the
  text is whole; its target is 44 px tall. Pressed, it reads Show less, and focus stays on it.
- Which words mattered (Pass 7.9 and 7.9.1) is a button with `aria-expanded` and `aria-controls`; pressed, focus stays
  on it. Its name is what it does next: Which words mattered while the section is closed, Hide words while it is open.
  The section’s line is `role="status"`, so the working line, the line for no word details and the busy line are
  announced when they appear. When the script puts the asking state in, it empties the line and fills it again a
  frame later, because a line that arrives with its text already in it is not announced; the line keeps its height
  meanwhile. Each group is an ordered list, read in order, largest first, which its label says in a visually hidden
  ending; the bars are `aria-hidden`. When Try again is pressed it goes with its line, and focus moves to the button
  over the section. Nothing in the section depends on colour. Both text buttons are 40 px high, and their focus
  outline is drawn inside those 40 px (`outline-offset: -4px`), round the label, so it crosses neither the sentence
  above nor the rule below.
- Your vote weight (Pass 7.10) is a `section` named by its heading, a region a screen reader can go to; its link is 24 px
  high and takes the usual outline. The line under a vote is text after the score, so a row reads: the post, You voted
  Real on 13 Oct 2026., the score, then how the vote settled. Its icon is `aria-hidden`: the words carry the meaning,
  and nothing depends on colour, because the five kinds differ in words and in icons as well as in ink.
- Each page has one `main` element. The website’s footer links are 44 px targets (Pass 7.8).
- The home example’s replay is hidden from assistive technology: the checking block is `aria-hidden`, and the result is
  in the page all along (see Motion).
- Website: the chart is an image with a text alternative and a visually hidden data table. Each Vote button on Needs votes
  says which post it is for.

## Decisions, Passes 5 to 7.10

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

**Pass 7.6.1: the third weight level**

- Before you vote, Voters gives one of three levels, low weight, medium weight or high weight, by the share of the score
  that comes from votes: under 20%, 20 to 49%, 50% and over (initial thresholds, 3.6). Low weight can give its reason
  instead, divided (10b); with no votes yet the row reads 0.
- High weight looks like the other levels. A bigger crowd share is not a stronger verdict, so nothing in the row gets
  bolder or coloured; the score above it already shows where the crowd leans.

**Pass 7.7: the pages the implementation needed, and trial E** (trial E was withdrawn in Pass 7.8)

- 21c, 22c, 22d, 27c to 27g, 29, 29b and 30 were added, and stay.
- The home was redrawn at brand scale (trial E): the side panel at its real size on a yellow tile beside a 76 px title,
  then the scale, three sections and the extension, on an off-white ground. Pass 7.8 withdrew it.
- Not taken, and still not: ticks or numbers on the strip; a band-coloured underline under the number; icons in the Menu;
  a last-checked line in the post header. Each would say again what the screen already says.

**Pass 7.8: the simpler home, one moment, and every other page reviewed**

- The home opens with the task. Shown both homes, the review preferred the Pass 7.1 one: the box is the first thing on the
  page, and nothing has to be read before it can be used. Pass 7.1’s look is the final design for every page; a restyle of
  the other pages at trial E’s scale was tried and shelved with it.
- Simple and striking are not opposites. Simple is about what a reader has to do and take in; striking needs one moment;
  the two meet when the moment takes no room, holds nothing up and leaves the page as it was. Here it is the example’s
  replay: 2.4 s, once, inside a card that was already there.
- The replay starts with its words, is a cut, and has no control (see Motion). One line turns it off.
- Enter checks. A paste box is filled by pasting, and what is pasted is most often a link, so Enter means go, as in a
  search box; Shift+Enter still gives a new line, as in a chat box.
- On the website the details and the history are dialogs, not pages: the result stays behind them, and Close returns to
  it. The panel keeps its pages with Back, because a 360 px panel has no room for a dialog over a result.
- A long text shows eight lines, which keeps the verdict in the first screen at 1280 px. The three lines of slack mean
  Show all never appears for the sake of a line or two, and a 280-character post is never cut.
- The privacy policy gives no contact address, by the team’s decision. What can’t be answered isn’t invited: the page no
  longer says “to ask about your data”, and it says that reports get no reply.
- The review’s fixes changed no style. Each was a layout that broke at some width or in some window, or a state that
  contradicted a rule this README already had.
- The reasons are the factors’ exact contributions and come with the score (system design, 13 Nov). Word-level reasons
  aren’t shown, so the SHAP step, `reasons_status`, the background fill-in and the states 09b and 09c bought nothing a
  reader could see; they are gone.
- One set of words. The score without its fact-check takes its band word; the seven finer words were a second scale, used
  in one sentence, and the API has no field for them.
- A private post gets no paste box, and a reason the client doesn’t know is treated the same way: the safe reading of an
  unknown reason is the one that offers less.
- The paste box says what it stores before anything is pasted, not after.

**Pass 7.9 and 7.9.1: which words mattered, on request**

- Asked for, not given. The words are worked out only when the reader presses the button, as the system design has it,
  so a result never waits for them. Pass 7.8 dropped word-level reasons from the result for what they cost; this brings
  them back as something that costs nothing until it is used.
- One line when closed. The button sits under the sentence it expands, so a details page changes by one line and the
  result screen not at all.
- The button looks like Show all, the system’s other disclosure: a line of underlined text. In a button’s weight, with
  no line under it, the label read as a heading over the rule that follows.
- Bars and no numbers. The three rows of the ledger are exact and add up; the words are direction and relative size.
  So the bars are muted, end well short of the column of values, carry no figure, and the line under them says that
  they don’t add up to the points.
- Direction is in the label, never in colour. Red and green belong to the verdict; the two groups look the same.
- A failure stays in the section. The score, its steps and the record are on the page already and stay usable.
- The label follows the section (Pass 7.9.1). Open reads Hide words in every state, closed reads Which words mattered:
  one rule, and the button always names what pressing it does. In Pass 7.9 it kept its question until words showed.
- Nothing is kept (Pass 7.9.1). Opening asks again, so the client holds no state for a closed section, and what is
  shown is never older than the press that opened it.
- Ordered lists (Pass 7.9.1). The order is the content: a screen reader gives each word its place in the list, and
  that is the rank the hidden bars show.

**Pass 7.10: your vote weight, privately and plainly**

- Where it stands. The block comes under the email address, above the links and buttons: where the account stands,
  then what can be done with it. How your vote is weighted moves into it; its hint was the block’s first sentence.
- Counts of settled votes, and no figure for the weight. The weight is a quantity of the model, capped while an account
  is new; a figure would read as a grade of the reader. The counts are facts that Your votes lets the reader check.
- Matches first. The sentence always says how many matched, None included, because a match is what makes the weight
  grow; it says how many didn’t only when any did, so a zero that says nothing is left out.
- Five kinds, five icons, two inks, no colour. The check and the cross are bare and in ink; the band glyphs beside them
  are discs in a band’s colour. Ink marks the two kinds that change the weight, grey the three that don’t.
- The website’s Account page lists the same votes, so its rows take the same line; from 720 px it stands under You
  voted.
- A long list scrolls. Six votes (19c2) are taller than the panel; three (19c) fit.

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
  the delay and stays inside the window. On 09, Tab shows the + button's tooltip at once, Escape hides it, and the next
  Tab shows Menu's. The calibration note shows on exactly the results drawn before anyone voted (05b, 09, 11, and 09b
  and 09c, which Pass 7.8 removed), and every explanation ends with the helpful question, with both buttons unpressed.
- Every piece of text and every control name of each Pass 7.5 screen was looked for in the same Pass 7.6 screen. What
  changed is only what this pass meant to change: the line under the number on results without a fact-check, and the +
  button's name, New check, which is now Check another post.
- Motion sampled with the Web Animations API, with and without reduced motion; the progress hint and Cancel checked at 3 s
  and 20 s.
- Pass 7.6.1: 10c went through every check above, at 360 and 320 px (621 and 647 px with Chrome's header;
  the vote ends at 601 px at 360).
- Pass 7.7: every website page went through the checks above at 1280, 390, 360 and 320 px. Every panel height is as in
  Pass 7.6.1; the six panel files that changed differ only in their Privacy links. (Trial E’s own checks went with it.)
- Pass 7.8: 101 tests in a real browser cover Enter in the paste box (website and panel); the example’s replay (its
  timing, in windows from 320 × 90 to 1280 × 800, with reduced motion, without scripts and with `ct.js` missing); the
  progress bar’s timer; Show all at 1280, 390 and 320 px; the two new dialogs; pages that fill their window; the line
  under the paste box; the private post; and the card of 21c at four widths. The copy rules were swept on all 82
  screens. The 28 website pages were measured at 320, 360, 390, 720, 1024, 1280, 1440 and 1920 px (224
  layouts) for sideways scroll, cut-off text, headings and small targets. Ids, ARIA references, names, headings and
  landmarks were audited on every screen. Nothing found. Compared pixel by pixel: with the line under the box taken out,
  21, 27 and 27b are as in Pass 7.6 at 1280, 1024, 720, 390 and 360 px (21 with reduced motion); of the 47 panel
  screens that Pass 7.7 also has, 35 are as they were at 360 and 320 px, and the 12 that differ are the ones this pass
  changed (01, 01b, 01c, 04, 04b, 07, 13, 14b, 19c, 20, 20b, 25e); 22, 22c and 22d look the same with the Show all
  markup as without it. At 360 px every new default state fits 700 px with Chrome’s header; the states over it at 320 px
  are the four they were (05b, 07d, 08, 13).
- Pass 7.8.1: 111 tests, ten of them new: the notice at four sizes (14b at 360 and 320 px, 27c at 1280 and 390 px),
  the policy’s sentence, 20c’s button and alert, 04d, the sums of 09f, the line under 04d’s box, and that no screen keeps
  the Pass 7.8 wording. Every other check above was run again on all 84 screens: 433 strings against the copy
  rules, the 28 website pages at eight widths (224 layouts), ids, names and landmarks. Nothing found. Compared
  with Pass 7.8 pixel by pixel, at 360 and 320 px and at 1280 and 390 px: of its 54 panel states only 14b and 20c differ,
  and of its 28 pages only 27c and 30. 04d and 09f fit 700 px with Chrome’s header at both panel widths (486 and
  663 px at 360 px); the sheet of 14b is 482 px tall at 360 px and 526 px at 320 px, inside its 660 px. The interface
  strings that Chapter 4 of the report quotes were looked for on the screens: all are there.
- Pass 7.9 and 7.9.1: 162 tests, 51 of them new, all on Which words mattered: the button on the five
  details pages, 11d among them (a disclosure, 40 px high, closed, the section hidden and empty, the asking state in a
  template); pressing it with the pointer, Enter and Space; that it reads Hide words whenever the section is open, in
  each of the eight frames, closes it in every state and, opened again, asks again (the event `ct-words-ask`, once for
  every opening and for Try again); the line’s announcement; the bar while the section is open, and with reduced motion
  in 16e and 22i, where it is redrawn once a second; the four states in the panel at 360 and 320 px and in the dialog
  at 1280 and 390 px (every string, ordered lists, the order and widths of the bars, hidden bars, no number and no
  band colour in the section, no line ending on one word); the focus outline, which crosses neither the sentence above
  nor the rule below; and that the dialog of 22j scrolls inside itself at 1280 × 800 and nowhere else. Every other
  check above was run again on all 92 screens: 450 strings against the copy rules, the 32 website
  pages at eight widths (256 layouts), ids, names and landmarks. Nothing found. Compared with Pass 7.8.1 pixel by
  pixel, at 360 and 320 px and at 1280 and 390 px: of its 56 panel states only 07d, 09f, 11d and 16d differ, and of its
  28 pages only 22e; in each the one difference is the new line and what it pushes down. Compared with the preview of
  Pass 7.9 the same way: only 16e, 16g and 16h, and 22i, 22k and 22l differ, in the button’s label alone.
- Pass 7.10: 317 tests, 155 of them new, all on Your vote weight and the lines in Your votes: the block on
  the nine Account frames at 360 and 320 px and at 1280 and 390 px (a section named by its heading, under the email
  address and above the links; its sentence word for word, in tabular figures, with no word alone on its last line;
  its link once on the page, 24 px high; canvas grey, at least 4.5:1, no band colour, no yellow, nothing that moves;
  the panel’s pages inside 700 px with Chrome’s header); the lines in 19c, 19c2, 26, 26b and 26d at the same widths
  (one a row, the row’s last; the words of each kind and an icon of its own, hidden from screen readers and no band
  glyph; ink or grey as the kind has it, never a band colour; under You voted from 720 px, in one column down the
  list, and across the row below it); that the counts on Account are the lines in Your votes at the same moment; the
  list before the first vote; and the order of Tab on 19e. Every other check above was run again on all 98
  screens: 471 strings against the copy rules, the 34 website pages at eight widths (272 layouts),
  ids, names and landmarks. Nothing found. Compared with Pass 7.9.1 pixel by pixel, at 360 and 320 px and at 1280 and
  390 px: of its 60 panel states only 19, 19b, 19c and 19d differ, and of its 32 pages only 26 and 26b.
