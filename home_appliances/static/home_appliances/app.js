/* Appliances app: phone tabs, chart ranges and crosshair, how-to sheet, staged controls, writes, rev poll.
   No native alert/confirm/prompt (bdh_sdk.lint). Writes answer "not yet" until the hub's ops land (M8b-2). */
(function () {
  "use strict";
  var main = document.querySelector("main.ha-app");
  if (!main) return;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var phone = function () { return window.matchMedia("(max-width: 600px)").matches; };
  var staged = false, sheetOpen = false;

  function toast(msg, level) {
    if (window.bdh && typeof window.bdh.toast === "function") { window.bdh.toast(msg, level || "info"); return; }
    var t = $("#ha-toast");
    if (!t) return;
    t.textContent = msg; t.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.hidden = true; }, 5000);
  }

  function csrf() { var i = $("input[name=csrfmiddlewaretoken]"); return i ? i.value : ""; }

  /* ---- phone tabs ---- */
  $$("[data-ha-tab]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      e.preventDefault();
      var tab = a.getAttribute("data-ha-tab");
      main.setAttribute("data-tab-sel", tab);
      $$("[data-ha-tab]").forEach(function (b) { b.setAttribute("aria-selected", b === a ? "true" : "false"); });
    });
  });

  /* ---- losing access: drop the data at once, whatever the user is doing (a denial is never deferred) ---- */
  var denied = false;
  function escapeText(t) { var d = document.createElement("div"); d.textContent = t; return d.innerHTML; }
  /* The hub stopped giving this visitor the history: every chart, its points and the readout go. */
  function denyHistory() {
    var panel = $(".ha-history");
    chartUrl = null;
    if (!panel || $(".ha-noaccess-line", panel)) return;
    $$(".ha-chartbox", panel).forEach(function (box) { box.parentNode.removeChild(box); });
    var chips = $(".ha-chips", panel); if (chips) chips.parentNode.removeChild(chips);
    var p = document.createElement("p");
    p.className = "ha-noaccess-line"; p.setAttribute("role", "status");
    p.textContent = "History isn't available here anymore.";
    panel.appendChild(p);
  }
  /* The page itself is no longer for this visitor (signed out, sharing or the app's grant revoked). */
  function denyAll(signedOut) {
    if (denied) return;
    denied = true; chartUrl = null; staged = false; sheetOpen = false;
    clearInterval(timer); timer = null;
    var back = main.getAttribute("data-index-url") || "./";
    main.removeAttribute("data-key");
    main.innerHTML = '<section class="ha-down ha-noaccess" role="status">' +
      '<p class="ha-empty-big">' + (signedOut ? "You're signed out." : "This isn't available to you anymore.") + "</p>" +
      '<a class="ha-btn ha-back-btn" href="' + escapeText(back) + '">Back to Appliances</a></section>';
  }
  /* 401/403/404, a redirect (to sign-in) or a page that isn't our JSON: the proxy or the app said no. */
  function refused(r) {
    if (r.status === 401 || r.status === 403 || r.status === 404) return true;
    if (r.redirected) return true;
    var ct = r.headers.get("content-type") || "";
    return r.ok && ct.indexOf("application/json") < 0;
  }

  /* ---- charts ---- */
  var chartUrl = main.getAttribute("data-chart-url");
  var range = (function () { var s = $(".ha-chip.ha-sel[data-ha-range]"); return s ? s.getAttribute("data-ha-range") : "24h"; })();
  var chartSeq = 0, lastAsk = "", chartTimer = null;
  function historyShown() {
    var panel = $(".ha-history");
    return !!panel && !document.hidden && panel.getClientRects().length > 0;
  }
  function drawn() { return $$(".ha-chartbox .ha-svg svg").length > 0; }

  function fill(box, c) {
    var holder = $(".ha-svg", box), note = $(".ha-cnote", box), retry = $("[data-ha-chart-retry]", box);
    box.classList.remove("ha-chart-loading");
    box.classList.toggle("ha-chart-empty", !!c.empty);
    if (note) note.textContent = c.note ? " · " + c.note : "";
    if (retry) retry.hidden = !c.retry;
    holder.innerHTML = c.svg || "";
    holder.setAttribute("data-points", JSON.stringify(c.points || []));
    $(".ha-readout", box).textContent = "";
  }
  function chartFetch(q, onCharts) {
    var seq = ++chartSeq;
    return fetch(chartUrl + q, { credentials: "same-origin" }).then(function (r) {
      if (refused(r)) {
        if (r.status === 404) denyAll(false); else denyHistory();
        return null;
      }
      return r.ok ? r.json() : null;
    }).then(function (j) {
      if (!j || !j.charts || seq !== chartSeq || denied || !chartUrl) return;  /* an older answer: drop it */
      onCharts(j.charts);
    }).catch(function () {});
  }
  /* All charts in one request, so the server puts them on one plot width (times line up down the stack).
     Only when History is on screen, and not again for the same range and width (the hub's history budget). */
  function refetchCharts(force) {
    clearTimeout(chartTimer);
    chartTimer = setTimeout(function () {
      var boxes = $$(".ha-chartbox[data-chart]");
      if (!chartUrl || !boxes.length || !historyShown()) return;
      var w = Math.round(boxes[0].getBoundingClientRect().width);
      if (w < 50) return;
      var q = "?range=" + encodeURIComponent(range) + "&w=" + w + "&phone=" + (phone() ? 1 : 0);
      if (!force && q === lastAsk) return;
      lastAsk = q;
      chartFetch(q, function (list) {
        list.forEach(function (c) { var box = $('.ha-chartbox[data-chart="' + c.id + '"]'); if (box) fill(box, c); });
      });
    }, 120);
  }
  /* "Try again" on one chart: just that chart, on the edges the drawn charts use. */
  main.addEventListener("click", function (e) {
    var b = e.target.closest("[data-ha-chart-retry]");
    if (!b || !chartUrl) return;
    var box = b.closest(".ha-chartbox"), other = $(".ha-chartbox .ha-svg svg[data-x0]");
    var w = Math.round(box.getBoundingClientRect().width);
    var q = "?range=" + encodeURIComponent(range) + "&w=" + w + "&phone=" + (phone() ? 1 : 0) +
      "&id=" + encodeURIComponent(box.getAttribute("data-chart"));
    if (other) q += "&x0=" + other.getAttribute("data-x0") + "&x1=" + other.getAttribute("data-x1");
    b.disabled = true;
    chartFetch(q, function (list) { if (list[0]) fill(box, list[0]); }).then(function () { b.disabled = false; });
  });

  $$("[data-ha-tab]").forEach(function (a) {
    a.addEventListener("click", function () { if (a.getAttribute("data-ha-tab") === "history") refetchCharts(); });
  });
  $$("[data-ha-range]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      e.preventDefault();
      range = a.getAttribute("data-ha-range");
      $$("[data-ha-range]").forEach(function (b) {
        var on = b === a; b.classList.toggle("ha-sel", on); b.setAttribute("aria-checked", on ? "true" : "false");
      });
      refetchCharts();
    });
  });
  var lastW = window.innerWidth, rt;
  window.addEventListener("resize", function () {
    clearTimeout(rt);
    rt = setTimeout(function () { if (Math.abs(window.innerWidth - lastW) > 40) { lastW = window.innerWidth; refetchCharts(); } }, 300);
  });
  if ($$(".ha-chartbox").length) { window.requestAnimationFrame(function () { refetchCharts(); }); }

  /* Crosshair: tap or move shows the nearest reading; it stays until the next tap. */
  main.addEventListener("pointerdown", crosshair);
  main.addEventListener("pointermove", function (e) { if (e.pointerType === "mouse") crosshair(e); });
  function crosshair(e) {
    var holder = e.target.closest && e.target.closest(".ha-svg");
    if (!holder) return;
    var svg = $("svg", holder), pts;
    try { pts = JSON.parse(holder.getAttribute("data-points") || "[]"); } catch (err) { pts = []; }
    if (!svg || !pts.length) return;
    var vb = svg.viewBox.baseVal, r = svg.getBoundingClientRect();
    var x = vb.x + (e.clientX - r.left) * vb.width / r.width;
    var best = null;
    pts.forEach(function (p) { if (!best || Math.abs(p.x - x) < Math.abs(best.x - x)) best = p; });
    var xh = $("line.xh", svg);
    if (xh) { xh.setAttribute("x1", best.x); xh.setAttribute("x2", best.x); xh.style.display = ""; }
    $(".ha-readout", holder.parentNode).textContent = best.t;
  }

  /* ---- how-to sheet ---- */
  var sheet = $("#ha-sheet"), lastFocus = null;
  function openSheet(id) {
    var tpl = document.getElementById("ha-sheet-" + id);
    if (!tpl || !sheet) return;
    var body = $(".ha-sheet-body", sheet);
    body.innerHTML = ""; body.appendChild(tpl.content.cloneNode(true));
    lastFocus = document.activeElement; sheet.hidden = false; sheetOpen = true;
    $(".ha-sheet-x", sheet).focus();
  }
  function closeSheet() {
    if (!sheet || sheet.hidden) return;
    sheet.hidden = true; sheetOpen = false;
    if (lastFocus) lastFocus.focus();
  }
  main.addEventListener("click", function (e) {
    var b = e.target.closest("[data-ha-sheet]");
    if (b) { openSheet(b.getAttribute("data-ha-sheet")); return; }
    if (e.target.closest("[data-ha-close]")) closeSheet();
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closeSheet(); hideForce(); } });

  /* ---- writes ---- */
  function resultIn(el) {
    var host = el.closest(".ha-override") || el.closest(".ha-controls") || el.closest(".ha-inc") || main;
    return $(".ha-result", host);
  }
  function post(body, el) {
    var url = main.getAttribute("data-action-url");
    if (!url) { toast("Changes aren't available here yet.", "warning"); return Promise.resolve(); }
    body.key = body.key || main.getAttribute("data-key") || el.getAttribute("data-key") || "";
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        var msg = res.j.words || res.j.error || (res.ok ? "Sent." : "Couldn't send that.");
        var out = resultIn(el);
        if (out) { out.textContent = msg; out.className = "ha-result " + (res.ok ? "" : "ha-tone-warn"); }
        toast(msg, res.ok ? "info" : "warning");
      }).catch(function () { toast("Can't reach the hub right now. Trying again.", "warning"); });
  }
  main.addEventListener("click", function (e) {
    var b = e.target.closest("[data-ha-act]");
    if (!b || b.disabled) return;
    e.preventDefault();
    var body = { op: b.getAttribute("data-ha-act") };
    ["control", "value", "id"].forEach(function (k) { var v = b.getAttribute("data-" + k); if (v !== null) body[k] = v; });
    post(body, b);
  });

  /* ---- staged controls (segment, stepper, switch) ---- */
  var ctl = $(".ha-controls");
  if (ctl) {
    var sendrow = $(".ha-sendrow", ctl), stay = $("[data-ha-stay]", ctl), pending = null;
    var home = document.createComment("sendrow");
    sendrow.parentNode.insertBefore(home, stay || sendrow);
    /* On a phone the Set/Cancel row (and the guests warning) goes right under the control that staged it,
       not at the bottom of the panel (ux finding 9). On the wall it stays at the bottom. */
    function place(row) {
      var after = phone() && row ? row : home, parent = after.parentNode;
      if (stay && stay.parentNode) stay.parentNode.removeChild(stay);
      sendrow.parentNode.removeChild(sendrow);
      var ref = after.nextSibling;
      if (stay) parent.insertBefore(stay, ref);
      parent.insertBefore(sendrow, ref);
    }
    function stage(p) {
      unstage(true); pending = p; staged = true;
      place($('.ha-ctl[data-control="' + p.control + '"]', ctl));
      $(".ha-btn[data-ha-send]", ctl).textContent = p.label;
      sendrow.hidden = false; if (stay) stay.hidden = false;
    }
    function unstage(silent) {
      if (pending && pending.undo) pending.undo();
      pending = null; staged = false;
      sendrow.hidden = true; if (stay) stay.hidden = true;
      if (!silent) $(".ha-result", sendrow).textContent = "";
    }
    $$(".ha-seg", ctl).forEach(function (seg) {
      seg.addEventListener("click", function (e) {
        var b = e.target.closest("button");
        if (!b || b.disabled || b.classList.contains("ha-reported")) return;
        b.classList.add("ha-staged");
        stage({ control: b.closest(".ha-ctl").getAttribute("data-control"), value: b.getAttribute("data-value"),
          label: "Set to " + b.getAttribute("data-label"), undo: function () { b.classList.remove("ha-staged"); } });
      });
    });
    $$(".ha-stepper", ctl).forEach(function (st) {
      var base = parseFloat(st.getAttribute("data-value")), lo = parseFloat(st.getAttribute("data-lo")),
        hi = parseFloat(st.getAttribute("data-hi")), step = parseFloat(st.getAttribute("data-step")) || 0.5,
        imperial = st.getAttribute("data-imperial") === "1", unit = st.getAttribute("data-unit") || (imperial ? "°F" : "°C"), scaldC = parseFloat(st.getAttribute("data-scald")),
        val = $(".ha-val", st), scald = $(".ha-scald", st.closest(".ha-ctl")), cur = base;
      if (isNaN(base)) return;
      var original = val.textContent;
      /* The server's stops: grid values that each read differently (one formatter, present.setpoint_parts), so
         every tap changes what's on screen, in °C and in °F. */
      var stops = [];
      try { stops = JSON.parse(st.getAttribute("data-stops") || "[]"); } catch (e) { stops = []; }
      function same(a, b) { return Math.abs(a - b) < 1e-9; }
      function textOf(v) { for (var i = 0; i < stops.length; i++) if (same(stops[i][0], v)) return stops[i][1]; return original; }
      function show() {
        val.textContent = same(cur, base) ? original : textOf(cur);
        val.classList.toggle("ha-staged", !same(cur, base));
        if (scald && !isNaN(scaldC)) scald.hidden = !(cur > scaldC);
      }
      $$("[data-step-dir]", st).forEach(function (b) {
        b.addEventListener("click", function () {
          var dir = parseInt(b.getAttribute("data-step-dir"), 10), next = null;
          for (var i = 0; i < stops.length; i++) {
            var v = stops[i][0];
            if (v < lo - 1e-9 || v > hi + 1e-9) continue;
            if (dir > 0 && v > cur + 1e-9) { next = v; break; }
            if (dir < 0 && v < cur - 1e-9) next = v;
          }
          if (next === null) return;
          var was = pending; cur = next;
          if (same(cur, base)) { if (was) { pending.undo = null; unstage(); } show(); return; }
          if (was) { was.undo = null; }
          stage({ control: st.closest(".ha-ctl").getAttribute("data-control"), value: String(cur),
            label: "Set to " + textOf(cur), undo: function () { cur = base; show(); } });
          show();
        });
      });
    });
    $$(".ha-toggle", ctl).forEach(function (t) {
      t.addEventListener("click", function () {
        if (t.disabled) return;
        if (t.classList.contains("ha-staged")) { unstage(); return; }
        t.classList.add("ha-staged");
        stage({ control: t.closest(".ha-ctl").getAttribute("data-control"), value: t.getAttribute("data-value"),
          label: t.getAttribute("data-label"), undo: function () { t.classList.remove("ha-staged"); } });
      });
    });
    ctl.addEventListener("click", function (e) {
      if (e.target.closest("[data-ha-cancel]")) { unstage(); return; }
      var s = e.target.closest("[data-ha-send]");
      if (s && pending) { post({ op: "command", control: pending.control, value: pending.value }, s); }
    });

    /* Send anyway: an in-page confirm, never native. Wall: under its own button; phone: a sheet. */
    var forceCtl = null, forceFrom = null;
    function anchor(btn, pop) {
      var box = $(".ha-pop-box", pop);
      box.style.marginLeft = "0px";
      if (phone()) return;
      var row = pop.getBoundingClientRect(), b = btn.getBoundingClientRect(), w = box.getBoundingClientRect().width;
      var left = Math.max(0, Math.min(b.left - row.left, row.width - w));
      box.style.marginLeft = left + "px";
      box.style.setProperty("--caret", Math.max(16, Math.min(w - 30, b.left + b.width / 2 - row.left - left - 7)) + "px");
    }
    ctl.addEventListener("click", function (e) {
      var f = e.target.closest("[data-ha-force]");
      if (f) {
        hideForce();
        forceCtl = f.getAttribute("data-ha-force"); forceFrom = f;
        var pop = $('[data-ha-forcebox="' + forceCtl + '"]', ctl);
        if (!pop) return;
        pop.hidden = false; anchor(f, pop); $("[data-ha-force-send]", pop).focus();
        return;
      }
      if (e.target.closest("[data-ha-wait]")) { hideForce(); return; }
      var fs = e.target.closest("[data-ha-force-send]");
      if (fs) {
        var body = { op: "command", force: true, control: forceCtl };
        if (pending && pending.control === forceCtl) body.value = pending.value;
        hideForce(); post(body, fs);
      }
    });
  }
  function hideForce() { $$("[data-ha-forcebox]").forEach(function (f) { f.hidden = true; }); }

  /* Hub down: "Try now" reloads; the poll below reloads by itself once the hub answers. */
  main.addEventListener("click", function (e) { if (e.target.closest("[data-ha-retry]")) window.location.reload(); });

  /* ---- rev poll: a cheap "has anything changed" check; paused while hidden so a background tab can't keep the app awake.
     It also carries the visitor's role and access: losing either drops the data at once, mid-interaction too. ---- */
  var revUrl = main.getAttribute("data-rev-url"), rev = main.getAttribute("data-rev"), timer = null;
  var pageRole = main.getAttribute("data-role"), pageKey = main.getAttribute("data-key");
  function poll() {
    if (document.hidden || !revUrl || denied) return;
    var q = "";
    if (pageKey) q = "?key=" + encodeURIComponent(pageKey) + (drawn() && historyShown() ? "&h=1" : "");
    fetch(revUrl + q, { credentials: "same-origin" }).then(function (r) {
      if (refused(r)) { denyAll(false); return null; }
      return r.ok ? r.json() : null;
    }).then(function (j) {
      if (!j || j.rev === undefined || denied) return;
      if (pageRole === "admin" && j.role && j.role !== "admin") { denyAll(true); return; }
      if (j.access && j.access.read === false) { denyAll(false); return; }
      if (j.access && j.access.history === false) denyHistory();
      if (main.hasAttribute("data-down")) { if (j.rev !== null && !j.unreachable) window.location.reload(); return; }
      if (String(j.rev) === String(rev) && (!j.role || j.role === pageRole)) return;
      if (staged || sheetOpen || (document.activeElement && document.activeElement.tagName === "INPUT")) return;
      window.location.reload();
    }).catch(function () {});
  }
  function schedule() { clearInterval(timer); timer = document.hidden || denied ? null : setInterval(poll, 5000); }
  document.addEventListener("visibilitychange", function () { schedule(); if (!document.hidden) { poll(); refetchCharts(); } });
  schedule();
})();
