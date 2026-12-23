(() => {
  const $ = (id) => document.getElementById(id);
  const stage = $("stage"), nav = $("nav"), empty = $("empty");
  let st = { items: [], nav_hide_s: 3, rotation_enabled: true, current: 0, version: -1 };
  let idx = 0, cur = null, next = null, timer = null, navTimer = null, sig = "";
  let holdPlaylist = false;

  const reportPresentation = () => {
    fetch("/api/presentation-state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hold: holdPlaylist }),
    }).catch(() => {});
  };

  const setPresentationHold = (hold) => {
    holdPlaylist = !!hold;
    clearTimeout(timer);
    timer = null;
    if (!holdPlaylist) schedule();
    reportPresentation();
  };
  const key = (it) => JSON.stringify([it.id, it.type, it.url, it.src, it.options, it.label]);
  const opt = (it, k, d) => (it.options && it.options[k] != null ? it.options[k] : d);
  const dur = (it) => it.duration_s || (it.type === "video" ? 0 : 20);

  function loadFont(files) {
    const f = files.find((n) => /flama/i.test(n)) || files[0];
    if (f && !document.fonts.check("1em Flama"))
      new FontFace("Flama", `url(/fonts/${encodeURIComponent(f)})`).load().then((ff) => document.fonts.add(ff)).catch(() => {});
  }

  function embed(it, wrap) {
    const z = Number(opt(it, "zoom", 1)) || 1, f = document.createElement("iframe");
    f.src = it.url; f.allow = "autoplay; fullscreen"; f.referrerPolicy = "no-referrer-when-downgrade";
    f.style.width = 100 / z + "%"; f.style.height = 100 / z + "%"; f.style.transform = `scale(${z})`;
    wrap.appendChild(f);
    return new Promise((res) => { f.onload = res; setTimeout(res, 6000); });
  }

  const reportCanva = (ctl) => {
    if (!ctl) return;
    const s = ctl.state();
    fetch("/api/canva-state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(s),
    }).catch(() => {});
  };

  // Canva-Diashow (v1-Port): Seitenwechsel per Hash #1..#N, Loop solange der Slide aktiv ist
  function canva(it, wrap, o) {
    wrap.classList.add("view-canva");
    const f = document.createElement("iframe");
    f.allow = "autoplay; fullscreen"; f.referrerPolicy = "no-referrer-when-downgrade";
    wrap.appendChild(f);
    const slideMs = Math.max(3, Number(opt(it, "slide_seconds", 10)) || 10) * 1000;
    const reloadMs = Math.max(5, Number(opt(it, "reload_minutes", 30)) || 30) * 6e4;
    let url = it.url, pages = Number(opt(it, "pages", 0)) || 0, page = 1, loadedAt = 0;
    let autoplay = true, loopIv = null;
    const maxPages = () => Math.max(pages, 1);
    const setPage = (p, manual) => {
      page = ((p - 1) % maxPages() + maxPages()) % maxPages() + 1;
      f.src = url + "#" + page;
      if (manual) {
        autoplay = false;
        restartLoop();
        setPresentationHold(true);
      }
      reportCanva(o.canva);
    };
    const load = () => {
      page = 1; loadedAt = Date.now();
      f.src = "about:blank";
      setTimeout(() => { f.src = url + "#1"; reportCanva(o.canva); }, 200);
    };
    const tick = () => {
      if (!autoplay) return;
      if (Date.now() - loadedAt > reloadMs) return load();
      setPage(page >= maxPages() ? 1 : page + 1, false);
    };
    const restartLoop = () => {
      if (loopIv) {
        clearInterval(loopIv);
        const ix = o.timers.indexOf(loopIv);
        if (ix >= 0) o.timers.splice(ix, 1);
        loopIv = null;
      }
      if (!autoplay) return;
      loopIv = setInterval(tick, slideMs);
      o.timers.push(loopIv);
    };
    o.canva = {
      step: (d) => setPage(page + Number(d || 0), true),
      setAutoplay: (on) => {
        autoplay = !!on;
        if (loopIv) clearInterval(loopIv);
        loopIv = null;
        if (autoplay) restartLoop();
        reportCanva(o.canva);
      },
      state: () => ({ page, pages: maxPages(), autoplay }),
    };
    const info = fetch("/api/canva-info?url=" + encodeURIComponent(it.url)).then((r) => r.json())
      .then((j) => { if (j.embed_url) url = j.embed_url; if (!pages && j.pages > 0) pages = j.pages; }).catch(() => {});
    o.ready = info.then(() => { load(); return new Promise((r) => { f.onload = () => { reportCanva(o.canva); r(); }; setTimeout(r, 6000); }); });
    o.start = () => restartLoop();
  }

  async function verse(wrap) {
    wrap.classList.add("verse");
    wrap.innerHTML = "<small>Tagesvers</small><p>…</p><b></b>";
    const fill = async () => {
      try {
        const v = await (await fetch("/api/verse")).json();
        wrap.querySelector("p").textContent = v.text; wrap.querySelector("b").textContent = v.ref;
      } catch (e) {}
    };
    await fill();
    wrap._refresh = fill;
  }

  function build(i) {
    const it = st.items[i], wrap = document.createElement("div");
    wrap.className = "slide";
    const o = { i, it, el: wrap, key: key(it), ready: null, timers: [] };
    if (it.type === "image") {
      const img = new Image();
      img.style.objectFit = opt(it, "fit", "contain");
      wrap.style.background = opt(it, "bg_color", "#000");
      o.ready = new Promise((r) => { img.onload = img.onerror = r; });
      img.src = it.src || "";
      wrap.appendChild(img);
    } else if (it.type === "video") {
      const v = document.createElement("video");
      v.muted = true; v.autoplay = true; v.playsInline = true;
      v.loop = !!it.duration_s || st.items.length < 2 || !st.rotation_enabled;
      v.style.objectFit = opt(it, "fit", "contain");
      v.onended = () => { if (o === cur) advance(1); };
      o.ready = new Promise((r) => { v.oncanplay = v.onerror = r; });
      v.src = it.src || "";
      o.video = v; wrap.appendChild(v);
    } else if (it.type === "verse_board") {
      const f = document.createElement("iframe");
      f.src = "/player/board/index.html?v=2" + (opt(it, "background_image", false) === true ? "&bg=1" : "");
      f.style.cssText = "width:100%;height:100%;border:0;background:#000";
      wrap.appendChild(f);
      o.ready = new Promise((r) => { f.onload = r; setTimeout(r, 4000); });
    } else if (it.type === "canva" && it.url) {
      canva(it, wrap, o);
    } else if (it.url) {
      o.ready = embed(it, wrap);
    } else o.ready = Promise.resolve();
    const rm = Number(opt(it, "reload_minutes", opt(it, "reload_min", 0)));
    if (rm > 0 && it.url && it.type !== "canva") o.timers.push(setInterval(() => { const f = wrap.querySelector("iframe"); if (f) f.src = it.url; }, rm * 6e4));
    stage.appendChild(wrap);
    return o;
  }

  function drop(o) { if (o) { o.timers.forEach(clearInterval); o.el.remove(); } }

  async function show(i, force) {
    if (!st.items.length) { drop(cur); drop(next); cur = next = null; empty.classList.remove("hidden"); renderNav(); return; }
    empty.classList.add("hidden");
    i = ((i % st.items.length) + st.items.length) % st.items.length;
    const o = next && next.i === i && next.key === key(st.items[i]) && !force ? next : (drop(next), build(i));
    next = null;
    await Promise.race([o.ready, new Promise((r) => setTimeout(r, 7000))]);
    const old = cur;
    if (old) { old.el.classList.remove("cur", "fade"); old.el.classList.add("prev"); }
    o.el.classList.add("cur", "fade");
    cur = o; idx = i;
    if (o.video) o.video.play().catch(() => {});
    if (o.start && !o.started) { o.started = true; o.start(); }
    if (o.el._refresh) o.el._refresh();
    if (old) setTimeout(() => drop(old), 700);
    fetch("/api/view", { method: "POST", body: JSON.stringify({ index: i }) }).catch(() => {});
    renderNav(); flashNav(); schedule();
  }

  function schedule() {
    clearTimeout(timer);
    if (holdPlaylist || !st.rotation_enabled || st.items.length < 2) return;
    const d = dur(st.items[idx]);
    if (d) timer = setTimeout(() => advance(1), d * 1000);
    const n = (idx + 1) % st.items.length;
    if (!next || next.i !== n) { drop(next); next = build(n); }
  }

  const advance = (d) => show(idx + d);

  function renderNav() {
    nav.innerHTML = "";
    st.items.forEach((it, i) => {
      const b = document.createElement("button");
      b.textContent = it.label || it.type; b.className = i === idx ? "on" : "";
      b.onclick = () => show(i);
      nav.appendChild(b);
    });
  }

  function flashNav() {
    clearTimeout(navTimer);
    if (!st.nav_hide_s || st.items.length < 2) { nav.classList.add("hidden"); return; }
    nav.classList.remove("hidden");
    navTimer = setTimeout(() => nav.classList.add("hidden"), st.nav_hide_s * 1000);
  }

  async function refresh(initial) {
    let s;
    try { s = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch (e) { return; }
    loadFont(s.fonts || []);
    const nsig = JSON.stringify(s.items.map(key)) + s.rotation_enabled;
    const changed = nsig !== sig;
    st = s; sig = nsig;
    if (initial) idx = s.current || 0;
    if (changed || initial) { drop(next); next = null; await show(Math.min(idx, Math.max(s.items.length - 1, 0)), true); }
    else { renderNav(); schedule(); }
  }

  function connect() {
    const es = new EventSource("/events");
    es.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (e.type === "config") refresh(false);
      else if (e.type === "goto") show(e.index);
      else if (e.type === "canva_step" && cur && cur.canva) cur.canva.step(e.delta);
      else if (e.type === "canva_autoplay" && cur && cur.canva) cur.canva.setAutoplay(e.enabled !== false);
      else if (e.type === "presentation_hold") setPresentationHold(e.enabled !== false);
      else if (e.type === "reload") location.reload();
    };
    es.onopen = () => refresh(false);
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight") advance(1); else if (e.key === "ArrowLeft") advance(-1); else return;
    flashNav();
  });
  document.addEventListener("mousemove", () => flashNav());

  refresh(true).then(connect);
})();
