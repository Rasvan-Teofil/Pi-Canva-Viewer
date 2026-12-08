// Pi-Screen · Ansichten per Pfeiltaste (Board, Canva), Diashow
(function () {
  "use strict";

  var cfg = window.PI_SCREEN_BOARD_CONFIG || {};
  var isHttp = location.protocol.indexOf("http") === 0;

  function setHint(el, text) { el.textContent = text || ""; el.hidden = !text; }

  // ---------------- Canva: Seitenwechsel über URL-Hash (#2, #3 …) ----------------
  var canva = (function () {
    var DEFAULT_CANVA = "https://www.canva.com/design/DAGeJOlW_fg/dcvDxGynTmQVinQOyVVR2Q/view?embed";
    var url = cfg.canvaEmbedUrl || DEFAULT_CANVA;
    var slideMs = Math.max(3, Number(cfg.canvaSlideSeconds) || 10) * 1000;
    var reloadMs = Math.max(5, Number(cfg.canvaReloadMinutes) || 30) * 60000;
    var pages = Number(cfg.canvaPages) || 0;          // 0 = automatisch über /canva/info
    var frame = document.getElementById("canva-frame");
    var hint = document.getElementById("canva-hint");
    var page = 1, loadedAt = 0, timer = null;

    function load() {
      page = 1;
      loadedAt = Date.now();
      // über about:blank, sonst wäre es nur ein Hash-Wechsel ohne Neuladen
      frame.src = "about:blank";
      setTimeout(function () { frame.src = url + "#1"; }, 200);
    }
    function next() {
      if (!navigator.onLine) { setHint(hint, "Keine Internetverbindung – Canva nicht erreichbar"); return; }
      setHint(hint, "");
      if (Date.now() - loadedAt > reloadMs) { load(); return; }   // Design-Änderungen holen
      var max = pages > 0 ? pages : 1;
      page = page >= max ? 1 : page + 1;
      frame.src = url + "#" + page;
    }
    function start() {
      stop();
      if (!frame.src || frame.src === "about:blank") load();
      timer = setInterval(next, slideMs);
    }
    function stop() { if (timer) { clearInterval(timer); timer = null; } }

    if (!pages && isHttp) {
      var ask = function () {
        fetch("/canva/info").then(function (r) { return r.json(); }).then(function (j) {
          if (j && j.pages > 0) pages = j.pages; else setTimeout(ask, 60000);
        }).catch(function () { setTimeout(ask, 60000); });
      };
      ask();
    }
    load();   // im Hintergrund vorladen
    return { available: true, start: start, stop: stop,
             state: function () { return { page: page, pages: pages }; } };
  })();

  // ---------------- Ansichten ----------------
  var controllers = { board: { available: true, start: function () {}, stop: function () {} }, canva: canva };
  var wanted = (cfg.views && cfg.views.length ? cfg.views : ["board", "canva"]);
  var all = Array.prototype.slice.call(document.querySelectorAll(".view"));
  var views = [];
  wanted.forEach(function (name) {
    var el = all.filter(function (v) { return v.getAttribute("data-view") === name; })[0];
    if (el && controllers[name] && controllers[name].available) views.push(el);
  });
  if (!views.length) views = [document.getElementById("view-board")];
  var names = views.map(function (v) { return v.getAttribute("data-view"); });
  var current = Math.max(0, names.indexOf(cfg.startView || "board"));

  // Seiten-Navigation (Pills unten links), aktive Ansicht hervorgehoben
  var LABELS = { board: "Board", canva: cfg.canvaLabel || "Church-Loop" };
  var nav = document.getElementById("view-nav");
  var pills = names.map(function (n) {
    var el = document.createElement("span");
    el.className = "view-pill";
    el.textContent = LABELS[n] || n;
    if (nav) nav.appendChild(el);
    return el;
  });
  if (nav && names.length < 2) nav.hidden = true;

  // Pills nur kurz nach einem Ansichtswechsel zeigen, dann ausblenden (NAV_HIDE_SECONDS, 0 = immer sichtbar)
  var navHideMs = Math.max(0, Number(cfg.navHideSeconds)) * 1000;
  var navTimer = null;
  function flashNav() {
    if (!nav) return;
    if (!navHideMs) { nav.classList.add("is-visible"); return; }
    nav.classList.add("is-visible");
    if (navTimer) clearTimeout(navTimer);
    navTimer = setTimeout(function () { nav.classList.remove("is-visible"); }, navHideMs);
  }

  function activate(i) {
    current = (i + views.length) % views.length;
    pills.forEach(function (p, k) { p.classList.toggle("is-active", k === current); });
    flashNav();
    all.forEach(function (v) {
      var on = v === views[current];
      v.classList.toggle("is-active", on);
      v.setAttribute("aria-hidden", on ? "false" : "true");
    });
    Object.keys(controllers).forEach(function (n) {
      if (n === names[current]) controllers[n].start(); else controllers[n].stop();
    });
    reclaimFocus();
  }

  // Tastaturfokus immer beim Hauptdokument halten (iframes schlucken sonst die Pfeiltasten)
  function reclaimFocus() {
    var a = document.activeElement;
    if (a && a.tagName === "IFRAME") a.blur();
    if (!document.hasFocus()) window.focus();
  }
  window.addEventListener("blur", function () { setTimeout(reclaimFocus, 50); });
  setInterval(reclaimFocus, 2000);

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowRight") { activate(current + 1); ev.preventDefault(); }
    else if (ev.key === "ArrowLeft") { activate(current - 1); ev.preventDefault(); }
  }, true);

  activate(current);

  window.PI_SCREEN_VIEWS = { activate: activate, state: function () {
    return { view: names[current], views: names, canva: canva.state() };
  } };
})();
