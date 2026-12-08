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
  /* The hub stopped giving this visitor the history: every chart, its points and the readout go, and the
     server's own refused line (the #ha-nohistory template, the same partial the server renders) takes their place. */
  function denyHistory(panel) {
    panel = panel || $(".ha-history");
    chartUrl = null; lastAsk = ""; clearTimeout(chartTimer);
    if (!panel || $(".ha-noaccess-line", panel)) return;
    $$(".ha-chartbox", panel).forEach(function (box) { box.parentNode.removeChild(box); });
    var chips = $(".ha-chips", panel); if (chips) chips.parentNode.removeChild(chips);
    var tpl = document.getElementById("ha-nohistory");
    if (tpl) panel.appendChild(tpl.content.cloneNode(true));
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
    /* Showing History again: the guard checks access first; the cached ask is reused only once that passes. */
    a.addEventListener("click", function () {
      if (a.getAttribute("data-ha-tab") === "history") guardPoll().then(function () { refetchCharts(); });
    });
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

  /* ---- the guard: one poll for everything protected on the page (review round 2) ----
     Protected data registers with attributes, and the guard asks the app (api/rev) about all of it:
       data-guard-admin on main    the page was drawn for an admin (admin data): a role drop signs it out;
       data-guard-read="<key>"     shows that appliance (the page's main, or one overview card);
       data-guard-history="<key>"  shows its history (the detail's History panel, a card's sparkline).
     Registered history is checked whether it's on screen or not (a phone's other tab), and a denial drops that
     data at once, mid-interaction too. The poll pauses only while the browser tab itself is hidden, so a
     background tab can't keep the app awake; showing it again checks first (plan §3, M8). */
  var revUrl = main.getAttribute("data-rev-url"), rev = main.getAttribute("data-rev"), timer = null;
  var pageRole = main.getAttribute("data-role");
  function sel(attr, key) { return "[" + attr + '="' + (window.CSS && CSS.escape ? CSS.escape(key) : key) + '"]'; }
  function registered(attr) {
    var seen = {}, out = [];
    $$("[" + attr + "]").forEach(function (el) { var k = el.getAttribute(attr); if (k && !seen[k]) { seen[k] = 1; out.push(k); } });
    return out;
  }
  /* Every registration has a last-verified time (reviews round 3 and 4). Only an explicit yes from the app
     verifies it; a no drops it; null, no answer, a 503 or a poll that never comes back verify nothing. A
     registration not verified within the deadline is cleared as if denied, by its kind's expire(), showing
     "Couldn't load just now" until a check passes (then the page reloads to redraw it). The deadline sweep runs
     on its own clock, never waiting on a fetch. History is asked about oldest-verified first (round-robin). */
  var verifiedAt = {}, stale = {};
  function deadline() { return +(main.getAttribute("data-guard-deadline") || 30000); }
  function stamp(kind, key, t) { verifiedAt[kind + key] = t; }
  function oldestFirst(kind, keys) {
    return keys.map(function (k, i) { return [verifiedAt[kind + k] || 0, i, k]; })
      .sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; }).map(function (x) { return x[2]; });
  }
  var CANT = "Couldn't load just now.";
  var NO_CHANGES = "No changes from the hub yet.";
  var BACK_HOME = "‹ All appliances";
  var SPARK_CANT = "24 h trend · Couldn't load just now";
  /* The hub-down note: the same words as the server's (tests pin it). It stays up beside data the deadline
     cleared, so the page says why, and it appears live when the hub goes away after the page was drawn. */
  var HUBDOWN = "Can't reach the hub right now. Trying again.";
  function hubDownNote() {
    return '<div class="ha-note ha-note-warn ha-hubdown" role="status" data-live><svg class="ha-ic" aria-hidden="true">' +
      '<use href="#ha-i-clock"/></svg><span class="ha-grow">' + HUBDOWN + "</span></div>";
  }
  function setHubDown(on) {
    if (main.hasAttribute("data-down")) return;  /* nothing drawn: the page's own big hub-down state says it */
    var n = $(".ha-hubdown", main);
    if (on && !n) {
      var at = $(".ha-dhead", main) || $("h1", main);
      if (at) at.insertAdjacentHTML("afterend", hubDownNote()); else main.insertAdjacentHTML("afterbegin", hubDownNote());
    } else if (!on && n && n.hasAttribute("data-live")) n.parentNode.removeChild(n);
    /* "No changes from the hub yet." is a claim about the hub; while it can't be asked, say that instead. */
    $$("[data-ha-nochanges]", main).forEach(function (el) { el.textContent = on ? CANT : NO_CHANGES; });
  }
  function checkingLine() {
    return '<p class="ha-empty-line ha-checking-line" role="status">' + CANT +
      ' <button type="button" class="ha-btn ha-btn-ghost ha-retry" data-ha-retry>Try again</button></p>';
  }
  /* The whole page can't be vouched for: everything goes but the hub-down note, which says why. */
  function clearMain() {
    chartUrl = null; clearTimeout(chartTimer); staged = false; sheetOpen = false;
    var down = $(".ha-hubdown", main) ? hubDownNote() : "";
    /* Every page but the overview keeps a way back (the wall has no browser back); the overview has none. It's
       always the generic one to the overview: a page's own link names the appliance, which can't be vouched for now. */
    var back = $(".ha-back", main) ?
      '<a class="ha-back" href="' + escapeText(main.getAttribute("data-index-url") || "./") + '">' + BACK_HOME + "</a>" : "";
    main.innerHTML = back + down + '<section class="ha-down" role="status"><p class="ha-empty-big">' + CANT + "</p>" +
      '<p class="ha-muted">This page keeps trying by itself.</p>' +
      '<button type="button" class="ha-btn" data-ha-retry>Try now</button></section>';
  }
  /* What's drawn from several registrations (the overview's summary): goes when any of them does. */
  function clearDerived() {
    $$("[data-guard-derived]").forEach(function (el) { if (el.parentNode) el.parentNode.removeChild(el); });
  }
  function dropRead(key) {
    clearDerived();
    $$(sel("data-guard-read", key)).forEach(function (el) {
      if (el === main) denyAll(false); else if (el.parentNode) el.parentNode.removeChild(el);
    });
  }
  function dropHistory(key) {
    lastAsk = "";
    $$(sel("data-guard-history", key)).forEach(function (el) {
      if (el.classList.contains("ha-history")) {
        $$(".ha-checking-line", el).forEach(function (n) { n.parentNode.removeChild(n); });
        denyHistory(el);
      } else if (el.parentNode) el.parentNode.removeChild(el);
    });
  }
  /* Every kind of registration, and how its data goes when it can't be verified in time. The sweep, the
     first stamps and the query all walk this table, so a kind added here is covered everywhere (a test
     fails if a template registers a kind that isn't in it). */
  var KINDS = {
    read: { attr: "data-guard-read", p: "r:", expire: function (key) {
      clearDerived();
      $$(sel("data-guard-read", key)).forEach(function (el) {
        if (el === main) { clearMain(); return; }
        staged = false; sheetOpen = false;
        el.innerHTML = '<p class="ha-empty-line ha-checking-line" role="status">' + CANT + "</p>";
        el.removeAttribute("href");
      });
    } },
    history: { attr: "data-guard-history", p: "h:", expire: function (key) {
      lastAsk = "";
      $$(sel("data-guard-history", key)).forEach(function (el) {
        if (el.classList.contains("ha-history")) {
          chartUrl = null; clearTimeout(chartTimer);
          $$(".ha-chartbox, .ha-chips, .ha-noaccess-line", el).forEach(function (n) { n.parentNode.removeChild(n); });
          if (!$(".ha-checking-line", el)) el.insertAdjacentHTML("beforeend", checkingLine());
        } else {
          el.innerHTML = '<span class="ha-spark-msg" role="status">' + SPARK_CANT + "</span>";
          el.classList.add("ha-spark-checking");
        }
      });
    } },
    /* Admin-only content (the hub's own incidents, found appliances, edits): the role is vouched for only by an
       answer from a reachable hub. */
    admin: { attr: "data-guard-admin", p: "a:", expire: function (key) {
      clearDerived();
      $$(sel("data-guard-admin", key)).forEach(function (el) {
        if (el === main) clearMain(); else if (el.parentNode) el.parentNode.removeChild(el);
      });
    } }
  };
  function eachKind(fn) { Object.keys(KINDS).forEach(function (name) { fn(name, KINDS[name]); }); }
  (function () {
    var t = Date.now();
    eachKind(function (name, K) { registered(K.attr).forEach(function (k) { stamp(K.p, k, t); }); });
  })();
  function guardQuery() {
    var q = [], reads = registered(KINDS.read.attr), hist = oldestFirst(KINDS.history.p, registered(KINDS.history.attr));
    if (reads.length) q.push("keys=" + reads.map(encodeURIComponent).join(","));
    if (hist.length) q.push("h=" + hist.map(encodeURIComponent).join(","));
    return q.length ? "?" + q.join("&") : "";
  }
  /* The one expiry path: not verified in time, cleared by its kind (the element stays registered where it
     can, so the guard keeps asking). */
  function unverified(name, key) {
    var K = KINDS[name];
    if (stale[K.p + key]) return;
    stale[K.p + key] = true;
    K.expire(key);
  }
  function sweep() {
    if (denied) return;
    var now = Date.now(), limit = deadline();
    eachKind(function (name, K) {
      registered(K.attr).forEach(function (k) { if (!denied && now - (verifiedAt[K.p + k] || 0) > limit) unverified(name, k); });
    });
  }
  /* What the guard does with an answer. Denials first, before anything can defer them; then the stamps. */
  /* Did a reachable hub answer? (rev null: the app has no view; unreachable: it is serving a cached one.) */
  function fresh(j) { return !!j && j.rev !== null && j.rev !== undefined && !j.unreachable; }
  function guardApply(j) {
    if (main.hasAttribute("data-guard-admin") && j.role && j.role !== "admin") { denyAll(true); return; }
    var acc = j.access || {}, now = Date.now(), back = false, live = fresh(j);
    /* The one place a registration is renewed, for every kind: only an explicit yes from a reachable hub.
       A cached (unreachable) answer still carries a rev and the old access flags; it renews nothing, so the
       deadline clears what it can't vouch for. Its denials still apply. */
    function ok(K, k) { if (!live) return; stamp(K.p, k, now); if (stale[K.p + k]) back = true; }
    Object.keys(acc).forEach(function (k) {
      if (denied) return;
      if (acc[k].read === false) { dropRead(k); return; }
      if (acc[k].history === false) dropHistory(k);
      if (acc[k].read === true) ok(KINDS.read, k);
      if (acc[k].history === true) ok(KINDS.history, k);
    });
    if (!denied && j.role === "admin") {
      registered(KINDS.admin.attr).forEach(function (k) { ok(KINDS.admin, k); });
    }
    if (back && !denied) window.location.reload();  /* verified again: redraw it from the server */
  }
  window.haGuard = { verifiedAt: verifiedAt, stale: stale, kinds: Object.keys(KINDS) };  /* read by the browser checks */
  /* A poll gives up before the next one is due, so a stalled request can't pile up (the sweep never waits). */
  var POLL_MS = 5000, POLL_TIMEOUT_MS = 4000, polling = false;
  function guardPoll() {
    if (!revUrl || denied || polling) return Promise.resolve(null);
    polling = true;
    var ctl = window.AbortController ? new AbortController() : null;
    var giveUp = ctl ? setTimeout(function () { ctl.abort(); }, POLL_TIMEOUT_MS) : null;
    return fetch(revUrl + guardQuery(), { credentials: "same-origin", signal: ctl ? ctl.signal : undefined }).then(function (r) {
      if (refused(r)) { denyAll(false); return null; }
      return r.ok ? r.json() : false;
    }).catch(function () { return false; }).then(function (j) {
      clearTimeout(giveUp); polling = false;
      if (denied || j === null) return null;
      /* No answer, or the app can't reach the hub: say so (the deadline clears what can't be checked). */
      if (!j || j.rev === undefined) { setHubDown(true); return null; }
      setHubDown(j.rev === null || !!j.unreachable);
      guardApply(j);
      return denied ? null : j;
    }).catch(function () { clearTimeout(giveUp); polling = false; return null; });
  }
  function poll() {
    if (document.hidden) return Promise.resolve(null);
    return guardPoll().then(function (j) {
      if (!j) return null;
      if (main.hasAttribute("data-down")) { if (j.rev !== null && !j.unreachable) window.location.reload(); return j; }
      if (String(j.rev) === String(rev) && (!j.role || j.role === pageRole)) return j;
      if (staged || sheetOpen || (document.activeElement && document.activeElement.tagName === "INPUT")) return j;
      window.location.reload();
      return j;
    });
  }
  function schedule() { clearInterval(timer); timer = document.hidden || denied ? null : setInterval(poll, POLL_MS); }
  /* The deadline runs on its own clock, hidden tab or not: no fetch (stalled, failing or paused) can hold it. */
  var sweepTimer = setInterval(function () { if (denied) clearInterval(sweepTimer); else sweep(); }, 1000);
  document.addEventListener("visibilitychange", function () {
    schedule();
    if (!document.hidden) poll().then(function (j) { if (j) refetchCharts(); });
  });
  schedule();
})();
