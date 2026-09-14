/* Idle-only reading carousel. No automatic scrolling while someone is reading/touching. */
(function () {
  var pauseUntil = Date.now() + 8000;
  var states = new WeakMap();
  function pause() { pauseUntil = Date.now() + 30000; }
  ['touchstart', 'pointerdown', 'wheel', 'keydown', 'focusin'].forEach(function (event) {
    document.addEventListener(event, pause, {passive: true});
  });
  document.addEventListener('visibilitychange', pause);
  setInterval(function () {
    var now = Date.now();
    if (now < pauseUntil || document.hidden || document.body.dataset.display === 'ambient' ||
        location.pathname.indexOf('/admin') === 0 || document.querySelector('dialog[open]') ||
        matchMedia('(prefers-reduced-motion: reduce)').matches ||
        !matchMedia('(min-width: 700px) and (min-height: 500px)').matches) return;
    var selector = matchMedia('(min-width: 1000px)').matches ? '#schedule, #tasks, .side-column' : '.layout';
    document.querySelectorAll(selector).forEach(function (panel) {
      var max = panel.scrollHeight - panel.clientHeight;
      if (panel.clientHeight === 0 || max < 2 || panel.contains(document.activeElement)) return;
      var state = states.get(panel) || {direction: 1, wait: now + 6000};
      states.set(panel, state);
      if (now < state.wait) return;
      panel.scrollTop += state.direction; // 20px/s; compatible with Android 10 WebView
      if (panel.scrollTop >= max - 1 || panel.scrollTop <= 0) {
        state.direction *= -1;
        state.wait = now + 6000; // linger at both ends rather than jumping back
      }
    });
  }, 50);
}());
