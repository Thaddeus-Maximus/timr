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

  var checkAll = document.getElementById("checkall");
  var boxes = Array.prototype.slice.call(document.querySelectorAll(".rowcheck"));
  var selected = document.getElementById("selected");
  function selectionChanged() {
    if (selected) selected.textContent = boxes.filter(function (b) { return b.checked; }).length + " selected";
    if (checkAll) checkAll.checked = boxes.length > 0 && boxes.every(function (b) { return b.checked; });
  }
  if (checkAll) checkAll.addEventListener("change", function () {
    boxes.forEach(function (b) { b.checked = checkAll.checked; });
    selectionChanged();
  });
  boxes.forEach(function (b) { b.addEventListener("change", selectionChanged); });
  selectionChanged();

  var here = location.pathname;
  document.querySelectorAll("[data-match]").forEach(function (a) {
    var active = a.dataset.match.split(/\s+/).some(function (m) {
      return m === "/" ? here === "/" : here.indexOf(m) === 0;
    });
    if (active) a.classList.add("active");
  });

  // Filters apply as you type or choose; no Filter button needed.
  document.querySelectorAll("form.filters").forEach(function (form) {
    var button = form.querySelector('button[type="submit"]');
    if (button) button.hidden = true;
    var pending = null;
    function submitSoon() {
      if (pending) clearTimeout(pending);
      pending = setTimeout(function () { form.submit(); }, 300);
    }
    form.querySelectorAll("input, select").forEach(function (el) {
      if (el.type === "hidden") return;
      el.addEventListener("change", submitSoon);
      if (el.tagName === "INPUT") el.addEventListener("input", submitSoon);
    });
  });

  // A back-dated start reveals a stop time and a one-go "Record event" button.
  var atInput = document.querySelector('input[name="at"]');
  var stopFields = document.getElementById("stop-fields");
  if (atInput && stopFields) {
    var endInput = stopFields.querySelector('input[name="end"]');
    var formError = document.getElementById("form-error");
    var showError = function (message) {
      if (!formError) return;
      formError.textContent = message;
      formError.hidden = !message;
    };
    var syncStop = function () {
      var on = !!atInput.value;
      stopFields.hidden = !on;
      endInput.required = false;   // don't block "Start timer" when a start time is set
      if (!on) showError("");
    };
    atInput.addEventListener("input", syncStop);
    atInput.addEventListener("change", syncStop);
    endInput.addEventListener("input", function () { showError(""); });
    syncStop();

    var record = stopFields.querySelector('[formaction="/add"]');
    if (record) record.addEventListener("click", function (e) {
      var message = "";
      if (!atInput.value) message = "Enter a start time.";
      else if (!endInput.value) message = "Enter a stop time.";
      else if (new Date(endInput.value) <= new Date(atInput.value))
        message = "Stop time must be after start time.";
      if (message) {
        e.preventDefault();
        showError(message);
      }
    });
  }

  // Client-side column sorting. A second click on the same header reverses it.
  document.querySelectorAll("table[data-sort-table]").forEach(function (table) {
    var tbody = table.tBodies[0];
    if (!tbody) return;
    var headers = Array.prototype.slice.call(table.querySelectorAll("th[data-sortkey]"));
    var currentKey = null, direction = 1;
    headers.forEach(function (th) {
      th.classList.add("sortable");
      th.addEventListener("click", function () {
        var key = th.dataset.sortkey;
        if (currentKey === key) direction = -direction;
        else { currentKey = key; direction = 1; }
        var idx = th.cellIndex;
        function value(row) {
          var cell = row.cells[idx];
          if (!cell) return "";
          return cell.dataset.sort !== undefined ? cell.dataset.sort : cell.textContent.trim();
        }
        var rows = Array.prototype.slice.call(tbody.rows);
        rows.sort(function (a, b) {
          var av = value(a), bv = value(b);
          var numeric = /^-?\d+(\.\d+)?$/.test(av) && /^-?\d+(\.\d+)?$/.test(bv);
          var cmp = numeric ? Number(av) - Number(bv)
                            : av.localeCompare(bv, undefined, { sensitivity: "base", numeric: true });
          return cmp * direction;
        });
        rows.forEach(function (row) { tbody.appendChild(row); });
        headers.forEach(function (h) {
          var arrow = h.querySelector(".arrow");
          if (arrow) arrow.textContent = h === th ? (direction === 1 ? " ↑" : " ↓") : "";
        });
      });
    });
  });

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
