(function () {
  "use strict";
  var COOKIE = "timr_user";

  function setUser(name) {
    localStorage.setItem(COOKIE, name);
    document.cookie = COOKIE + "=" + encodeURIComponent(name) + "; path=/; max-age=31536000; SameSite=Lax";
  }

  function hasCookie() {
    return document.cookie.split(";").some(function (p) {
      return p.trim().split("=")[0] === COOKIE;
    });
  }

  // Remember the choice in the browser; the cookie tells the server which
  // person's file to open on the next request (no auth, just a selection).
  document.querySelectorAll(".person").forEach(function (btn) {
    btn.addEventListener("click", function () {
      setUser(btn.dataset.user);
      location.href = "/";
    });
  });
  if (!hasCookie() && localStorage.getItem(COOKIE)) {
    setUser(localStorage.getItem(COOKIE));
    location.reload();
    return;
  }
  if (hasCookie()) {
    localStorage.setItem(COOKIE, decodeURIComponent(
      document.cookie.split(";").map(function (p) { return p.trim(); })
        .find(function (p) { return p.startsWith(COOKIE + "="); }).split("=").slice(1).join("=")));
  }

  function pad(n) { return String(n).padStart(2, "0"); }

  function tick() {
    document.querySelectorAll("[data-start]").forEach(function (el) {
      var start = new Date(el.dataset.start);
      if (isNaN(start)) return;
      var secs = Math.max(0, Math.floor((Date.now() - start.getTime()) / 1000));
      var h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60), s = secs % 60;
      el.textContent = pad(h) + ":" + pad(m) + ":" + pad(s) + " elapsed";
    });
  }
  tick();
  setInterval(tick, 1000);

  // Catch a timer started or stopped from another tab or the CLI, and a switch
  // of person made elsewhere, without waiting for a manual refresh.
  var status = document.getElementById("status");
  if (status) {
    var current = status.dataset.open || "";
    var currentUser = status.dataset.user || "";
    setInterval(function () {
      fetch("/api/status", { cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) return;
          var open = d.open ? String(d.open.line) : "";
          if (d.user !== currentUser || open !== current) location.reload();
        })
        .catch(function () {});
    }, 20000);
  }
})();
