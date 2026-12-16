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

  document.querySelectorAll("#record-tabs .tab").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.querySelectorAll("#record-tabs .tab").forEach(function (b) {
        b.classList.toggle("active", b === btn);
      });
      document.querySelectorAll("[data-panel]").forEach(function (panel) {
        panel.hidden = panel.dataset.panel !== btn.dataset.tab;
      });
    });
  });

  // Show the most recent weeks first in the 52-week activity chart.
  document.querySelectorAll(".heatmap").forEach(function (el) {
    el.scrollLeft = el.scrollWidth;
  });

  document.querySelectorAll("tr[data-href]").forEach(function (row) {
    row.style.cursor = "pointer";
    row.addEventListener("click", function (e) {
      if (e.target.closest("input, button, a, label")) return;
      location.href = row.dataset.href;
    });
  });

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

  // Desktop uses native date + time pickers; mobile keeps one datetime picker.
  function dtField(name) { return document.querySelector('.dtfield[data-dt="' + name + '"]'); }
  function dtValue(name) {
    var f = dtField(name);
    if (!f) return "";
    if (matchMedia("(max-width: 700px)").matches) return f.querySelector(".dt-native").value.trim();
    return (f.querySelector(".dt-date").value + " " + f.querySelector(".dt-time").value).trim();
  }
  function pad(n) { return String(n).padStart(2, "0"); }
  var syncStop = null;
  function nowText() {
    var d = new Date();
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " +
           pad(d.getHours()) + ":" + pad(d.getMinutes());
  }
  function syncDt() {
    document.querySelectorAll(".dtfield").forEach(function (f) {
      var mobile = matchMedia("(max-width: 700px)").matches;
      f.querySelector(".dt-date").disabled = mobile;
      f.querySelector(".dt-time").disabled = mobile;
      f.querySelector(".dt-native").disabled = !mobile;
    });
  }
  window.addEventListener("resize", syncDt);
  syncDt();
  document.querySelectorAll(".dt-now").forEach(function (b) {
    b.addEventListener("click", function () {
      var f = b.closest(".dtfield");
      var v = nowText();
      f.querySelector(".dt-date").value = v.slice(0, 10);
      f.querySelector(".dt-time").value = v.slice(11);
      f.querySelector(".dt-native").value = v.replace(" ", "T");
      syncDt();
      if (typeof syncStop === "function") syncStop();
    });
  });

  // A back-dated start reveals a stop time and a one-go "Record event" button.
  var atField = dtField("at");
  var stopFields = document.getElementById("stop-fields");
  if (atField && stopFields) {
    var endField = dtField("end");
    var formError = document.getElementById("form-error");
    var showError = function (message) {
      if (!formError) return;
      formError.textContent = message;
      formError.hidden = !message;
    };
    syncStop = function () {
      var on = !!dtValue("at");
      stopFields.hidden = !on;
      if (!on) showError("");
    };
    atField.querySelectorAll("input").forEach(function (el) {
      el.addEventListener("input", syncStop);
      el.addEventListener("change", syncStop);
    });
    endField.querySelectorAll("input").forEach(function (el) {
      el.addEventListener("input", function () { showError(""); });
    });
    syncStop();

    var record = stopFields.querySelector('[formaction="/add"]');
    if (record) record.addEventListener("click", function (e) {
      var a = dtValue("at"), b = dtValue("end"), message = "";
      if (!a) message = "Enter a start time.";
      else if (!b) message = "Enter a stop time.";
      else {
        var av = new Date(a.replace(" ", "T")), bv = new Date(b.replace(" ", "T"));
        if (!isNaN(av) && !isNaN(bv) && bv <= av) message = "Stop time must be after start time.";
      }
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
