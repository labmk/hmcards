/* HMCards' one script, enhancement only: every page works with it off.
 *
 * 1. Pressed and busy: a submitted form marks its submitter aria-busy and disables it after the
 *    event, so the press shows and cannot repeat; pageshow clears it when the browser restores
 *    the page from its back cache. The empty touchstart listener makes :active apply on iOS.
 * 2. The camera in the corner (web.camera) and every link with data-camera: the photo picker opens at once and
 *    the photo is sent when it is there. Without this script they lead to the scan page.
 * 3. About: the version read again, no-store, from the unauthenticated version route (healthz), and
 *    whether this is the installed copy or a tab (hmkit design/webapp.md §7c).
 * 4. The children (web.strip): a sideways swipe over the page follows the next or the previous one's link. Not from the screen's edge, where iOS's own Back
 *    starts, and not over something that scrolls or takes typing.
 * 5. Select: a tap marks a card, the header counts them and what they are worth; Move and Remove ask first.
 * 6. The two squares of the scan page (web.photo_form): a photo chosen is sent at once, with where the
 *    device is. The browser asks for that itself; refused or too slow, the photo goes without.
 * 7. Language and variant on a result (web.picker): a change is sent at once.
 * 8. A photo of several cards (web.photo_page): a card whose value is still being asked for is read again until it is
 *    there, and so is the whole list when Back brings it from the browser's cache. The ticks stay as they are.
 */
document.addEventListener('submit', function (e) {
  var b = e.submitter;
  if (!b) return;
  b.setAttribute('aria-busy', 'true');
  setTimeout(function () { b.disabled = true; });
});
window.addEventListener('pageshow', function () {
  document.querySelectorAll('[aria-busy="true"]').forEach(function (b) { b.removeAttribute('aria-busy'); b.disabled = false; });
});
document.addEventListener('touchstart', function () {}, { passive: true });
(function () {
  var version = document.getElementById('about-version');
  if (version) {
    var mode = document.getElementById('about-mode');
    var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone;
    if (standalone) mode.textContent = mode.dataset.installed;
    fetch(version.dataset.health, {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (j) {
      if (j && j.version) version.textContent = j.version;
    }).catch(function () {});
  }
})();
(function () {
  var tabs = document.querySelector('nav.subjects');
  if (tabs) {
    var on = tabs.querySelector('.on');
    var from = null;
    document.addEventListener('touchstart', function (e) {
      var p = e.touches[0];
      from = e.touches.length === 1 && p.clientX > 24 && p.clientX < window.innerWidth - 24
        && !e.target.closest('.top, .find, .scroll, details[open], dialog, input, select, textarea') ? {x: p.clientX, y: p.clientY} : null;
    }, {passive: true});
    document.addEventListener('touchend', function (e) {
      if (!from || !on || document.body.classList.contains('selecting')) return;
      var dx = e.changedTouches[0].clientX - from.x, dy = e.changedTouches[0].clientY - from.y;
      from = null;
      if (Math.abs(dx) < 60 || Math.abs(dx) < 2 * Math.abs(dy) || String(window.getSelection())) return;
      var to = dx < 0 ? on.nextElementSibling : on.previousElementSibling;
      if (to) location.href = to.href;
    }, {passive: true});
  }
})();
(function () {
  var asked = null;
  function here() {       // the place as the contract writes it, '' when there is none
    asked = asked || new Promise(function (done) {
      if (!navigator.geolocation) return done('');
      navigator.geolocation.getCurrentPosition(function (p) {
        done(p.coords.latitude.toFixed(6) + ',' + p.coords.longitude.toFixed(6));
      }, function () { done(''); }, {timeout: 5000, maximumAge: 300000});
    });
    return asked;
  }
  var quick = document.getElementById('quick'), note = document.getElementById('busy'), corner = document.querySelector('.corner');
  var inputs = document.querySelectorAll('.shoot input[type=file]');
  if (inputs.length && navigator.permissions) {
    navigator.permissions.query({name: 'geolocation'}).then(function (s) { if (s.state === 'granted') here(); }).catch(function () {});
  }
  if (quick) {
    var pick = quick.elements.photo;
    document.addEventListener('click', function (e) {
      if (!e.target.closest('a.corner, a[data-camera]')) return;
      e.preventDefault();
      pick.click();
    });
    pick.addEventListener('change', function () {
      if (!pick.files.length) return;
      note.hidden = false;
      corner.setAttribute('aria-busy', 'true');
      here().then(function (place) { quick.elements.place.value = place; quick.submit(); });
    });
    window.addEventListener('pageshow', function () { quick.reset(); note.hidden = true; corner.removeAttribute('aria-busy'); });
  }
  inputs.forEach(function (input) {
    input.addEventListener('change', function () {
      if (!input.files.length) return;
      var form = input.form, label = input.closest('label'), word = label.querySelector('[data-busy]');
      var idle = word.textContent;
      label.setAttribute('aria-busy', 'true');
      word.textContent = word.dataset.busy;
      here().then(function (place) { form.elements.place.value = place; form.submit(); });
      window.addEventListener('pageshow', function () { form.reset(); word.textContent = idle; }, {once: true});
    });
  });
})();
(function () {
  var change = document.querySelector('form.change');
  if (change) change.addEventListener('change', function () { change.setAttribute('aria-busy', 'true'); change.submit(); });
})();
(function () {
  if (!document.querySelector('.pick')) return;
  var left = 15;
  function read() {
    fetch(location.href, {cache: 'no-store'}).then(function (r) { return r.ok ? r.text() : ''; }).then(function (html) {
      var fresh = new DOMParser().parseFromString(html, 'text/html');
      document.querySelectorAll('.pick a[data-late]').forEach(function (a) {
        var now = fresh.getElementById(a.id);
        if (now) a.replaceWith(document.importNode(now, true));
      });
    }).catch(function () {}).then(wait);
  }
  function wait() { if (left-- > 0 && document.querySelector('.pick a[data-late]')) setTimeout(read, 2000); }
  wait();
  window.addEventListener('pageshow', function (e) { if (e.persisted) location.reload(); });
})();
(function () {
  var list = document.querySelector('.tiles[data-counted]'), bars = window.hmBars;
  if (!list || !bars) return;
  var on = false, acts = document.querySelectorAll('.acts [data-act]');
  function chosen() { return [].slice.call(list.querySelectorAll('.sel')); }
  function tell() {
    var got = chosen(), cents = got.reduce(function (n, li) { return n + Number(li.dataset.cents); }, 0);
    var euro = new Intl.NumberFormat(list.dataset.lang, {style: 'currency', currency: 'EUR'}).format(cents / 100);
    bars.count(list.dataset.counted.replace('{n}', got.length), cents ? list.dataset.worth.replace('{euro}', euro) : '');
    acts.forEach(function (b) { b.disabled = !got.length; });
  }
  document.addEventListener('hm:select', function (e) {
    on = e.detail.on;
    list.querySelectorAll('li').forEach(function (li) {
      li.classList.remove('sel');
      var a = li.querySelector('a');
      if (on) { a.setAttribute('role', 'button'); a.setAttribute('aria-pressed', 'false'); } else { a.removeAttribute('role'); a.removeAttribute('aria-pressed'); }
    });
    if (on) tell();
  });
  list.addEventListener('click', function (e) {
    var li = on && e.target.closest('li');
    if (!li) return;
    e.preventDefault();
    li.querySelector('a').setAttribute('aria-pressed', String(li.classList.toggle('sel')));
    tell();
  });
  list.addEventListener('keydown', function (e) { if (on && e.key === ' ') { e.preventDefault(); e.target.click(); } });
  acts.forEach(function (b) {
    b.addEventListener('click', function () {
      var ask = document.getElementById('ask-' + b.dataset.act);
      ask.querySelector('[name=ids]').value = chosen().map(function (li) { return li.dataset.id; }).join(',');
      ask.showModal();
    });
  });
  document.querySelectorAll('dialog.ask [data-close]').forEach(function (b) { b.addEventListener('click', function () { b.closest('dialog').close(); }); });
})();
