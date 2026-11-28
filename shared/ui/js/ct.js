/* CrowdTrust motion, Pass 7.1: the marker glide and the progress bar. Pass 7.6 adds Escape for tooltips.
 * Pass 7.8 adds the paste box's keys, a strip that glides when it comes into view, the example that plays its check once,
 * and Show all for a long post on the result page. Pass 7.9 adds the button that opens Which words mattered
 * (Pass 7.9.1: its label follows the section, and opening asks again).
 * Vanilla JavaScript, no dependencies.
 *
 *   CT.glide(stripElement)            Glide the marker from 50 to the score: one small overshoot, 600 ms.
 *                                     Runs on page load for every .ct-strip[data-ct-score]. Call it again after
 *                                     rendering a new result. Does nothing when reduced motion is on.
 *                                     Pass 7.8: a strip marked data-ct-glide="view" glides once, when it comes
 *                                     into view (the example on the home), not while it is still off screen.
 *
 *   The example's replay (Pass 7.8)   A box marked data-ct-replay (the example on the home) plays its check once,
 *                                     when Checking this post… comes into view: its bar fills over 2.2 s as a 2.4 s
 *                                     check would, completes, and 0.2 s later the result is there and its marker
 *                                     glides from 50. It starts with the words, not with the whole card, so it is
 *                                     never seen standing at 0% in a window that cuts the card.
 *                                     Only the two motions above are used: no fade, no loop, no Replay control.
 *                                     The page asks for it before its first paint with class ct-replay on the html
 *                                     element, so the result never flashes first; not with reduced motion.
 *   CT.progress(progressElement, o)   Fill the bar with elapsed time; hold at 90% until finish() is called.
 *                                     Options: { typical: 10000, elapsed: 0 }. Returns { finish(), stop() }.
 *                                     The hint shows after 3 s ("Usually about 10 seconds"); after 20 s it reads
 *                                     "Taking longer than usual" and Cancel appears. The hint is a role="status"
 *                                     region that stays in the page while empty, so each change is announced once.
 *
 *   Tooltips (Pass 7.6)               CSS shows an icon button's tip on hover and on keyboard focus. Escape hides the tips
 *                                     on show until the pointer leaves that button or focus moves on (WCAG 2.2, 1.4.13).
 *
 *   The paste box (Pass 7.8)          Enter in a .ct-paste__box submits its form, as in a one-line field; Shift+Enter
 *                                     starts a new line. While an input method is composing, Enter is left to it.
 *                                     The form's own submit handler does the rest: the check and its messages.
 *
 *   A long post (Pass 7.8)            On the result page a post text of twelve lines or more shows its first eight, and
 *                                     the button under it (.ct-post__more, Show all) is shown; pressed, the whole text
 *                                     shows and the button reads Show less. A shorter text is left whole and the
 *                                     button stays hidden. Lines are counted again when the window or the font changes.
 *
 *   Which words mattered (Pass 7.9)   In How this score was built, a button (.ct-words__toggle) opens and closes the
 *   CT.words(button, open)            section it controls (aria-controls). Open, the button reads Hide words; closed,
 *                                     Which words mattered (Pass 7.9.1: in every state). Nothing is kept: each
 *                                     time the section opens, and when Try again (.ct-words__retry) is pressed,
 *                                     it is given the asking state from the template that follows it, a line
 *                                     (role="status", announced) and the progress bar, which runs, and the
 *                                     section sends the event ct-words-ask. On that event, ask the service
 *                                     (GET /posts/{post_id}/explanation) and put the answer in the section: the
 *                                     words, a line that there are none, or that the service is busy. The
 *                                     bar stops its timer when it leaves the section or the section closes.
 *                                     Leave open out to switch.
 *
 * Nothing else moves. With reduced motion, the marker is placed at once and the bar steps once a second.
 */
(function () {
  'use strict';

  var GLIDE = { duration: 600, overshoot: 2, peak: 0.72, out: 'cubic-bezier(.25,.7,.35,1)', back: 'ease-in-out' };
  var PROGRESS = { typical: 10000, cap: 0.9, hintAfter: 3000, slowAfter: 20000 };
  var query = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  function reducedMotion() { return !!(query && query.matches); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  /* ------------------------------------------------------------------ marker glide */
  function glide(strip) {
    if (!strip) return null;
    var marker = strip.querySelector('.ct-strip__marker');
    var score = parseFloat(strip.getAttribute('data-ct-score'));
    if (!marker || isNaN(score)) return null;
    strip.style.setProperty('--ct-score', score);
    if (reducedMotion() || typeof marker.animate !== 'function') return null;
    var past = clamp(score + (score >= 50 ? GLIDE.overshoot : -GLIDE.overshoot), 0, 100);
    return marker.animate([
      { left: '50%', easing: GLIDE.out },
      { left: past + '%', offset: GLIDE.peak, easing: GLIDE.back },
      { left: score + '%' }
    ], { duration: GLIDE.duration });
  }

  /* ------------------------------------------------------------------ progress bar */
  function fraction(elapsed, typical) { return clamp(elapsed / typical, 0, PROGRESS.cap); }

  /* Change the page only when a value changes, so the hint (role="status") is announced once, not on every frame. */
  function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
  function setHidden(node, hidden) { if (node.hidden !== hidden) node.hidden = hidden; }

  function render(el, elapsed, typical) {
    var fill = el.querySelector('.ct-progress__fill');
    var f = fraction(elapsed, typical);
    if (fill) fill.style.width = (f * 100).toFixed(1) + '%';
    var now = String(Math.round(f * 100));
    if (el.getAttribute('aria-valuenow') !== now) el.setAttribute('aria-valuenow', now);
    var hintId = el.getAttribute('aria-describedby');
    var hint = hintId ? document.getElementById(hintId) : null;
    if (hint) {
      setText(hint, elapsed >= PROGRESS.slowAfter ? 'Taking longer than usual'
        : elapsed >= PROGRESS.hintAfter ? 'Usually about ' + Math.round(typical / 1000) + ' seconds' : '');
    }
    var cancelId = el.getAttribute('data-ct-cancel');
    var cancel = cancelId ? document.getElementById(cancelId) : null;
    if (cancel) setHidden(cancel, elapsed < PROGRESS.slowAfter);
  }

  function progress(el, options) {
    if (!el) return null;
    var o = options || {};
    var typical = o.typical || parseFloat(el.getAttribute('data-ct-typical')) || PROGRESS.typical;
    var start = Date.now() - (o.elapsed != null ? o.elapsed : (parseFloat(el.getAttribute('data-ct-elapsed')) || 0));
    var stopped = false, timer = null, framed = false;

    function tick() {
      if (stopped) return;
      render(el, Date.now() - start, typical);
      framed = !reducedMotion();
      timer = framed ? window.requestAnimationFrame(tick) : window.setTimeout(tick, 1000);
    }
    /* Pass 7.8: the handle is cancelled as what it is, a frame or a timeout. Frames and timeouts are numbered separately,
       so cancelling it as both, as before, could cancel another timer on the page that happened to have the same number. */
    function halt() {
      stopped = true;
      if (timer === null) return;
      if (framed) window.cancelAnimationFrame(timer); else window.clearTimeout(timer);
      timer = null;
    }
    tick();
    return {
      finish: function () {
        halt();
        var fill = el.querySelector('.ct-progress__fill');
        if (fill) fill.style.width = '100%';
        el.setAttribute('aria-valuenow', '100');
      },
      stop: halt
    };
  }

  /* ------------------------------------------------------------------ tooltips */
  function tips() {
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      Array.prototype.forEach.call(document.querySelectorAll('.ct-iconbutton:hover, .ct-iconbutton:focus-visible'), function (b) {
        if (!b.querySelector('.ct-tip') || b.hasAttribute('data-ct-tip-off')) return;
        b.setAttribute('data-ct-tip-off', '');
        function clear() {
          b.removeAttribute('data-ct-tip-off');
          b.removeEventListener('pointerleave', clear);
          b.removeEventListener('blur', clear);
        }
        b.addEventListener('pointerleave', clear);
        b.addEventListener('blur', clear);
      });
    });
  }

  /* ------------------------------------------------------------------ the paste box's keys */
  function keys() {
    document.addEventListener('keydown', function (e) {
      var box = e.target;
      if (e.key !== 'Enter' || !box || !box.classList || !box.classList.contains('ct-paste__box')) return;
      if (e.shiftKey || e.altKey || e.isComposing || e.keyCode === 229) return;
      var form = box.form;
      if (!form) return;
      e.preventDefault();
      if (typeof form.requestSubmit === 'function') { form.requestSubmit(); return; }
      var button = form.querySelector('[type="submit"]');
      if (button) button.click();
    });
  }

  /* A strip further down the page glides when it comes into view: once, when 60% of it shows. */
  function glideInView(strip) {
    if (!('IntersectionObserver' in window) || reducedMotion()) { glide(strip); return; }
    var io = new window.IntersectionObserver(function (entries) {
      if (!entries.some(function (e) { return e.isIntersecting; })) return;
      io.disconnect();
      glide(strip);
    }, { threshold: 0.6 });
    io.observe(strip);
  }

  /* ------------------------------------------------------------------ the example plays its check once */
  var REPLAY = { typical: 2400, done: 2200, cut: 2400 };

  function replay(box) {
    var root = document.documentElement;
    var strip = box.querySelector('.ct-strip[data-ct-score]');
    var bar = box.querySelector('.ct-progress');
    root.setAttribute('data-ct-replay-on', '');
    if (!bar || !root.classList.contains('ct-replay') || reducedMotion() || !('IntersectionObserver' in window)) {
      root.classList.remove('ct-replay');   /* the result as drawn; its marker still glides when it comes into view */
      if (strip) glideInView(strip);
      return;
    }
    /* It starts when half of the words over the bar (Checking this post…) are in view. Waiting for most of the card
       would leave those words and an empty bar standing still in a window that cuts the card, as if the page had stopped. */
    var io = new window.IntersectionObserver(function (entries) {
      if (!entries.some(function (e) { return e.isIntersecting; })) return;
      io.disconnect();
      var run = progress(bar, { typical: REPLAY.typical, elapsed: 0 });
      window.setTimeout(function () { run.finish(); }, REPLAY.done);
      window.setTimeout(function () {
        root.classList.remove('ct-replay');   /* the cut: the result shows, Checking this post… is hidden again */
        glide(strip);
      }, REPLAY.cut);
    }, { threshold: 0.5 });
    io.observe(bar.previousElementSibling || bar);
  }

  /* ------------------------------------------------------------------ a long post on the result page: Show all */
  var MORE = { lines: 8, slack: 3 };   /* eight lines show (components.css); a text is cut only if that hides more than three */

  /* Count the text's lines as it would be whole, and cut it or leave it. An open text is left as it is. */
  function fitMore(button) {
    var text = document.getElementById(button.getAttribute('aria-controls'));
    if (!text || button.getAttribute('aria-expanded') === 'true') return;
    text.classList.remove('is-cut');
    var line = parseFloat(window.getComputedStyle(text).lineHeight);
    var long = line > 0 && Math.round(text.scrollHeight / line) > MORE.lines + MORE.slack;
    text.classList.toggle('is-cut', long);
    button.hidden = !long;
  }

  function more() {
    var buttons = document.querySelectorAll('.ct-post__more');
    if (!buttons.length) return;
    function fitAll() { Array.prototype.forEach.call(buttons, fitMore); }
    document.addEventListener('click', function (e) {
      var button = e.target && e.target.closest ? e.target.closest('.ct-post__more') : null;
      var text = button ? document.getElementById(button.getAttribute('aria-controls')) : null;
      if (!text) return;
      var open = button.getAttribute('aria-expanded') !== 'true';
      button.setAttribute('aria-expanded', open ? 'true' : 'false');
      button.textContent = open ? 'Show less' : 'Show all';
      text.classList.toggle('is-cut', !open);
      if (open) return;
      /* back at eight lines, everything under the text has moved up: keep the button in view, so the reader is not left
         somewhere further down the page */
      var r = button.getBoundingClientRect();
      if (r.top < 0 || r.bottom > window.innerHeight) button.scrollIntoView({ block: 'nearest' });
    });
    fitAll();
    window.addEventListener('resize', fitAll);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitAll);   /* the web font moves the line breaks */
  }

  /* ------------------------------------------------------------------ which words mattered: the button and its section */
  function wordsStop(section) {
    if (section.ctRun) { section.ctRun.stop(); section.ctRun = null; }
    if (section.ctWatch) { section.ctWatch.disconnect(); section.ctWatch = null; }
  }

  /* The section as it is while the service is asked: the line and the bar, from the template that follows the section.
     Then the event ct-words-ask, on which the client asks the service and puts the answer in the section. */
  function wordsAsk(section) {
    var template = section.nextElementSibling;
    if (!template || !template.content) return false;
    wordsStop(section);
    while (section.firstChild) section.removeChild(section.firstChild);
    section.appendChild(template.content.cloneNode(true));
    var bar = section.querySelector('.ct-progress'), line = section.querySelector('[role="status"]');
    if (bar) {
      section.ctRun = progress(bar, { elapsed: 0 });
      /* the answer takes the bar's place: its timer stops then */
      section.ctWatch = new window.MutationObserver(function () { if (!section.contains(bar)) wordsStop(section); });
      section.ctWatch.observe(section, { childList: true });
    }
    /* A status line is announced when its text changes, not when it arrives with its text in it. So the line is emptied
       and filled again a frame later; it keeps its height meanwhile, so nothing under it moves. */
    if (line && line.firstChild) {
      var kept = document.createDocumentFragment();
      line.style.minHeight = line.offsetHeight + 'px';
      while (line.firstChild) kept.appendChild(line.firstChild);
      window.requestAnimationFrame(function () { line.appendChild(kept); line.style.minHeight = ''; });
    }
    section.dispatchEvent(new window.CustomEvent('ct-words-ask', { bubbles: true }));
    return true;
  }

  function words(button, open) {
    var section = button ? document.getElementById(button.getAttribute('aria-controls')) : null;
    if (!section) return;
    var was = !section.hidden;
    if (open == null) open = !was;
    button.setAttribute('aria-expanded', open ? 'true' : 'false');
    setHidden(section, !open);
    /* Pass 7.9.1: the label follows the section, not what it holds. Open, in any state, it reads Hide words */
    var ask = button.querySelector('.ct-words__ask'), hide = button.querySelector('.ct-words__hide');
    if (ask && hide) { setHidden(ask, open); setHidden(hide, !open); }
    if (!open) wordsStop(section);
    else if (!was) wordsAsk(section);   /* opening asks again: nothing is kept from the last time */
  }

  function wordsButtons() {
    document.addEventListener('click', function (e) {
      var target = e.target && e.target.closest ? e.target : null;
      var button = target ? target.closest('.ct-words__toggle') : null;
      if (button) { words(button); return; }
      var again = target ? target.closest('.ct-words__retry') : null, section = again ? again.closest('.ct-words') : null;
      if (!section || !section.id || !wordsAsk(section)) return;
      button = document.querySelector('.ct-words__toggle[aria-controls="' + section.id + '"]');
      if (button) button.focus();   /* Try again went with the line it stood under: focus goes to the button over the section */
    });
  }

  /* ------------------------------------------------------------------ on load */
  function init() {
    tips();
    keys();
    more();
    wordsButtons();
    Array.prototype.forEach.call(document.querySelectorAll('[data-ct-replay]'), replay);
    Array.prototype.forEach.call(document.querySelectorAll('.ct-strip[data-ct-score]'), function (strip) {
      if (strip.closest('[data-ct-replay]')) return;   /* the replay glides it */
      if (strip.getAttribute('data-ct-glide') === 'view') glideInView(strip); else glide(strip);
    });
    Array.prototype.forEach.call(document.querySelectorAll('.ct-progress[data-ct-elapsed]'), function (el) {
      if (el.hasAttribute('data-ct-live')) {
        progress(el);
      } else {
        render(el, parseFloat(el.getAttribute('data-ct-elapsed')) || 0,
          parseFloat(el.getAttribute('data-ct-typical')) || PROGRESS.typical);   /* a still frame, as drawn */
      }
    });
  }

  window.CT = { glide: glide, progress: progress, words: words, reducedMotion: reducedMotion };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
