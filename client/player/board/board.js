// Pi-Screen Board · Uhr, Datum, Vers des Tages
(function () {
  "use strict";

  var TZ = "Europe/Berlin";
  var cfg = window.PI_SCREEN_BOARD_CONFIG || {};
  var verses = window.PI_SCREEN_VERSES || [];

  var clockFmt = new Intl.DateTimeFormat("de-DE", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false });
  var dateFmt = new Intl.DateTimeFormat("de-DE", { timeZone: TZ, weekday: "long", day: "numeric", month: "long", year: "numeric" });
  var keyFmt = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });

  var elClock = document.getElementById("clock");
  var elDate = document.getElementById("date");
  var elText = document.getElementById("verse-text");
  var elRef = document.getElementById("verse-ref");
  var currentDay = "";

  // YouVersion-Tagesbild: nur mit ?bg=1 oder ?bg=votd (vom Hub pro Slide schaltbar)
  var BG_BASE = "https://votd-background-images-prod.storage.googleapis.com/";
  var bgParam = new URLSearchParams(location.search).get("bg");
  var bgEnabled = bgParam === "1" || bgParam === "votd";
  var bgRetry = null;

  // Tag im Jahr (1..366) aus dem Berliner Kalenderdatum (YYYY-MM-DD)
  function dayOfYear(isoDate) {
    var p = isoDate.split("-");
    var d = Date.UTC(+p[0], +p[1] - 1, +p[2]);
    return Math.min(366, Math.floor((d - Date.UTC(+p[0], 0, 0)) / 86400000));
  }

  // Bild vorladen, erst bei Erfolg anwenden; bei Fehler bleibt der schwarze ICF-Hintergrund
  function loadBackground(isoDate) {
    if (!bgEnabled) return;
    clearTimeout(bgRetry);
    var url = BG_BASE + dayOfYear(isoDate) + ".jpg";
    var img = new Image();
    img.onload = function () {
      if (isoDate !== currentDay) return;
      document.getElementById("bg-photo").style.setProperty("--bg-image", 'url("' + url + '")');
      document.documentElement.classList.add("has-bg");
    };
    img.onerror = function () {
      if (isoDate !== currentDay) return;
      document.documentElement.classList.remove("has-bg");
      bgRetry = setTimeout(function () { loadBackground(isoDate); }, 30 * 60 * 1000);
    };
    img.src = url;
  }

  // Tagesnummer seit 1970 für das Berliner Kalenderdatum -> stabiler Index pro Tag
  function dayIndex(isoDate) {
    var p = isoDate.split("-");
    return Math.floor(Date.UTC(+p[0], +p[1] - 1, +p[2]) / 86400000);
  }

  function renderVerse(text, ref, version) {
    elText.textContent = "„" + text + "“";
    elRef.textContent = ref;
    if (version) {
      var tag = document.createElement("span");
      tag.className = "verse-version";
      tag.textContent = version;
      elRef.appendChild(tag);
    }
    elText.className = "verse-text" + (text.length > 150 ? " long" : text.length > 90 ? " medium" : "");
  }

  // Lokaler Vers sofort, danach Vers des Tages von YouVersion über den Board-Server (/verse)
  var verseRetry = null;
  function showVerse(isoDate) {
    if (verses.length) {
      var v = verses[dayIndex(isoDate) % verses.length];
      renderVerse(v.text, v.ref, "");
    }
    loadRemoteVerse(isoDate);
  }

  function loadRemoteVerse(isoDate) {
    clearTimeout(verseRetry);
    if (location.protocol === "file:") return;
    fetch("/verse", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (isoDate !== currentDay) return;
        if (j && j.ok && j.text && j.date === isoDate) {
          renderVerse(j.text, j.reference, j.version);
        } else if (!j || j.source !== "local") {
          verseRetry = setTimeout(function () { loadRemoteVerse(isoDate); }, 30 * 60 * 1000);
        }
      })
      .catch(function () {
        verseRetry = setTimeout(function () { loadRemoteVerse(isoDate); }, 30 * 60 * 1000);
      });
  }

  function tick() {
    var now = new Date();
    elClock.textContent = clockFmt.format(now);
    var day = keyFmt.format(now);
    if (day !== currentDay) {
      currentDay = day;
      elDate.textContent = dateFmt.format(now);
      showVerse(day);
      loadBackground(day);
    }
  }

  tick();
  setInterval(tick, 1000);

})();
