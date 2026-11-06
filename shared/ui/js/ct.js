/* CrowdTrust motion, Pass 7.1: the marker glide and the progress bar. Pass 7.6 adds Escape for tooltips.
 * Vanilla JavaScript, no dependencies.
 *
 *   CT.glide(stripElement)            Glide the marker from 50 to the score: one small overshoot, 600 ms.
 *                                     Runs on page load for every .ct-strip[data-ct-score]. Call it again after
 *                                     rendering a new result. Does nothing when reduced motion is on.
 *   CT.progress(progressElement, o)   Fill the bar with elapsed time; hold at 90% until finish() is called.
 *                                     Options: { typical: 10000, elapsed: 0 }. Returns { finish(), stop() }.
 *                                     The hint shows after 3 s ("Usually about 10 seconds"); after 20 s it reads
 *                                     "Taking longer than usual" and Cancel appears. The hint is a role="status"
 *                                     region that stays in the page while empty, so each change is announced once.
 *
 *   Tooltips (Pass 7.6)               CSS shows an icon button's tip on hover and on keyboard focus. Escape hides the tips
 *                                     on show until the pointer leaves that button or focus moves on (WCAG 2.2, 1.4.13).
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
    var stopped = false, timer = null;

    function tick() {
      if (stopped) return;
      render(el, Date.now() - start, typical);
      timer = reducedMotion() ? window.setTimeout(tick, 1000) : window.requestAnimationFrame(tick);
    }
    function halt() {
      stopped = true;
      if (timer !== null) { window.clearTimeout(timer); window.cancelAnimationFrame(timer); }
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

  /* ------------------------------------------------------------------ on load */
  function init() {
    tips();
    Array.prototype.forEach.call(document.querySelectorAll('.ct-strip[data-ct-score]'), glide);
    Array.prototype.forEach.call(document.querySelectorAll('.ct-progress[data-ct-elapsed]'), function (el) {
      if (el.hasAttribute('data-ct-live')) {
        progress(el);
      } else {
        render(el, parseFloat(el.getAttribute('data-ct-elapsed')) || 0,
          parseFloat(el.getAttribute('data-ct-typical')) || PROGRESS.typical);   /* a still frame, as drawn */
      }
    });
  }

  window.CT = { glide: glide, progress: progress, reducedMotion: reducedMotion };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
