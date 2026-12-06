/* Optional enhancements. Every page works without this file.
   - Light/dark toggle (data-theme on <html>; no saved choice follows the system).
   - Close the language and menu dropdowns on outside click or Escape.
   - Stable / Beta filter on the timeline.
   - Language: remember a manual choice; on the very first visit to the root
     page only, pick a language from the browser settings. */
(function () {
  "use strict";
  var root = document.documentElement;
  var LANG_KEY = "showpc-lang";
  var THEME_KEY = "showpc-theme";

  function load(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return "blocked"; }
  }
  function save(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* storage off */ }
  }

  /* Language */
  document.addEventListener("click", function (ev) {
    var a = ev.target && ev.target.closest ? ev.target.closest("a[data-lang]") : null;
    if (a) save(LANG_KEY, a.getAttribute("data-lang"));
  });
  if (root.getAttribute("data-root") === "1" && load(LANG_KEY) === null) {
    var supported = (root.getAttribute("data-langs") || "").split(" ");
    var prefs = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || ""];
    var pick = supported[0];
    for (var i = 0; i < prefs.length; i++) {
      var base = String(prefs[i]).toLowerCase().split("-")[0];
      if (supported.indexOf(base) !== -1) { pick = base; break; }
    }
    save(LANG_KEY, pick);
    if (pick !== supported[0]) {
      var target = document.querySelector('a[data-lang="' + pick + '"]');
      if (target) { window.location.replace(target.href); return; }
    }
  }

  /* Theme */
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  function effectiveTheme() {
    var set = root.getAttribute("data-theme");
    if (set === "light" || set === "dark") return set;
    return media && media.matches ? "light" : "dark";
  }
  Array.prototype.forEach.call(document.querySelectorAll("[data-theme-toggle]"), function (btn) {
    function label() {
      btn.setAttribute("aria-label", btn.getAttribute(effectiveTheme() === "dark" ? "data-label-light" : "data-label-dark"));
    }
    btn.hidden = false;
    label();
    btn.addEventListener("click", function () {
      var next = effectiveTheme() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      save(THEME_KEY, next);
      label();
    });
    if (media && media.addEventListener) media.addEventListener("change", label);
  });

  /* Dropdowns */
  var drops = document.querySelectorAll("details.lang, details.menu");
  document.addEventListener("click", function (ev) {
    Array.prototype.forEach.call(drops, function (d) {
      if (d.open && !d.contains(ev.target)) d.open = false;
    });
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    Array.prototype.forEach.call(drops, function (d) {
      if (d.open) { d.open = false; d.querySelector("summary").focus(); }
    });
  });

  /* Channel filter */
  Array.prototype.forEach.call(document.querySelectorAll("[data-channel-filter]"), function (bar) {
    var scope = document.getElementById(bar.getAttribute("data-target"));
    var status = document.querySelector('[data-filter-status="' + bar.getAttribute("data-target") + '"]');
    if (!scope) return;
    var items = scope.querySelectorAll("[data-channel]");
    var buttons = bar.querySelectorAll("button[data-channel]");
    bar.hidden = false;
    Array.prototype.forEach.call(buttons, function (btn) {
      btn.addEventListener("click", function () {
        var want = btn.getAttribute("data-channel");
        var shown = 0;
        Array.prototype.forEach.call(buttons, function (b) { b.setAttribute("aria-pressed", b === btn ? "true" : "false"); });
        Array.prototype.forEach.call(items, function (el) {
          var hide = want !== "all" && el.getAttribute("data-channel") !== want;
          el.hidden = hide;
          if (!hide) shown++;
        });
        Array.prototype.forEach.call(scope.querySelectorAll(".month-group"), function (g) {
          g.hidden = !g.querySelector("[data-channel]:not([hidden])");
        });
        if (status) {
          status.textContent = (bar.getAttribute("data-status") || "")
            .replace("{shown}", shown).replace("{total}", items.length);
        }
      });
    });
  });
  /* Header: if the nav links overflow (long labels in some languages, narrow
     desktop windows), switch to the menu button instead of clipping them. */
  var header = document.querySelector(".site-header");
  var nav = header ? header.querySelector(".nav") : null;
  function fitNav() {
    if (!header || !nav) return;
    header.classList.remove("nav-collapsed");
    if (nav.scrollWidth > nav.clientWidth + 1) header.classList.add("nav-collapsed");
  }
  fitNav();
  window.addEventListener("resize", fitNav);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitNav);
})();
