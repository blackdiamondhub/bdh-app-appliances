"""Screenshots and the 601-1920 px width sweep (M8b-1 acceptance). Playwright 1.49.

    python tools/shots/shoot.py http://127.0.0.1:8000/home_appliances/ out/

Writes PNGs plus ``sweep.json``; exits 1 if the sweep finds overflow, small targets or console errors.
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/") + "/", Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
WALL, PHONE = (1920, 1080), (390, 844)
DESKTOPS = [(1280, 800), (1440, 900), (1680, 1050)]

# name, path, query, sizes, action (JS run before the shot, or None)
SHOTS = [
    ("overview", "", "fx=sp_like", [WALL, PHONE] + DESKTOPS, None),
    ("overview-night", "", "fx=sp_like&clock=night", [WALL, PHONE], None),
    ("overview-guest", "", "fx=sp_like&as=guest", [WALL, PHONE], None),
    ("heater", "a/rheem-wh/", "fx=sp_like", [WALL, PHONE] + DESKTOPS, None),
    ("heater-night", "a/rheem-wh/", "fx=sp_like&clock=night", [WALL, PHONE], None),
    ("heater-staged", "a/rheem-wh/", "fx=maintenance_due",
     [WALL, PHONE], "document.querySelector('.ha-seg button[data-value=high_demand]').click()"),
    ("heater-sendanyway", "a/rheem-wh/", "fx=maintenance_due",
     [WALL, PHONE], "document.querySelector('[data-ha-force]').click()"),
    ("heater-readings", "a/rheem-wh/", "fx=sp_like", [PHONE],
     "document.querySelector('details.ha-more').open = true"),
    ("heater-history-phone", "a/rheem-wh/", "fx=sp_like&tab=history&range=7d", [PHONE], None),
    ("heater-howto", "a/rheem-wh/", "fx=maintenance_due", [WALL, PHONE],
     "document.querySelector('[data-ha-sheet]').click()"),
    ("hp1", "a/arctic-hp1/", "fx=sp_like", [WALL, PHONE], None),
    ("hp1-30d", "a/arctic-hp1/", "fx=sp_like&range=30d", [WALL], None),
    ("hp1-guest-history", "a/arctic-hp1/", "fx=sp_like&as=guest&tab=history", [PHONE], None),
    ("hp2-incident", "a/arctic-hp2/", "fx=incident_family_hidden_child", [WALL, PHONE], None),
    ("hp2-howto", "a/arctic-hp2/", "fx=sp_like", [WALL, PHONE], "document.querySelector('[data-ha-sheet]').click()"),
    ("lights-guest", "a/govee-deck/", "fx=sp_like&as=guest", [WALL, PHONE], None),
    ("feeder", "a/petkit-cat/", "fx=sp_like", [WALL, PHONE], None),
    ("changes", "a/rheem-wh/changes", "fx=sp_like", [WALL, PHONE], None),
    ("details", "a/rheem-wh/details", "fx=sp_like", [WALL, PHONE], None),
    ("control-off", "a/rheem-wh/", "fx=control_off_admin", [WALL, PHONE], None),
    ("control-stopped", "a/rheem-wh/", "fx=control_stopped", [WALL], None),
    ("cap-reached", "a/rheem-wh/", "fx=cap_reached", [WALL, PHONE], None),
    ("override", "a/rheem-wh/", "fx=override_active", [PHONE], None),
    ("override-night", "a/rheem-wh/", "fx=override_active&clock=night", [WALL, PHONE], None),
    ("hp2-history-empty", "a/arctic-hp2/", "fx=sp_like&tab=history", [WALL, PHONE], None),
    ("heater-sendanyway-temp", "a/rheem-wh/", "fx=maintenance_due",
     [WALL, PHONE], "document.querySelector('[data-ha-force=setpoint]').click()"),
    ("hub-down-detail", "a/arctic-hp1/", "fx=hub_down", [WALL, PHONE], None),
    ("hub-down-changes", "a/arctic-hp1/changes", "fx=hub_down", [WALL], None),
    ("imperial-heater", "a/rheem-wh/", "fx=imperial", [WALL], None),
    ("empty-admin", "", "fx=empty_admin", [WALL, PHONE], None),
    ("empty-guest", "", "fx=guest_nothing&as=guest", [WALL, PHONE], None),
    ("no-connector", "", "fx=no_connector_since", [WALL], None),
    ("mapping-error", "", "fx=mapping_error", [WALL], None),
    ("being-removed", "", "fx=being_removed", [WALL], None),
    ("found", "", "fx=found_one", [WALL], None),
    ("stale", "", "fx=stale_offline", [WALL, PHONE], None),
    ("unreachable", "", "fx=hub_unreachable", [WALL, PHONE], None),
    ("unreachable-heater", "a/rheem-wh/", "fx=hub_unreachable", [WALL, PHONE], None),
    ("hub-down", "", "fx=hub_down", [WALL, PHONE], None),
    ("urgent-unshared-admin", "", "fx=urgent_unshared", [WALL], None),
    ("urgent-unshared-guest", "", "fx=urgent_unshared&as=guest", [WALL], None),
    ("hub-incident", "", "fx=hub_incident", [WALL], None),
    ("history-only", "a/arctic-hp1/", "fx=incident_history_only", [PHONE], None),
    # Review round 1: a chart over the hub's history budget ("Try again"), and history refused at load.
    ("hp1-retry", "a/arctic-hp1/", "fx=sp_like&throttle=cop", [WALL, PHONE], None),
    ("hp1-retry-phone-history", "a/arctic-hp1/", "fx=sp_like&throttle=cop&tab=history", [PHONE], None),
    ("hp1-noaccess", "a/arctic-hp1/", "fx=sp_like&deny=arctic-hp1", [WALL], None),
    ("hp1-noaccess-guest", "a/arctic-hp1/", "fx=guest_shared&as=guest&deny=arctic-hp1", [WALL], None),
    # Not Stefan's appliances: another vendor's plain electric tank (2 modes, whole °F grid, no hot-water estimate,
    # no vacation) and a heat pump that reports only water out (ux review of the generic pages).
    ("other-heater", "a/tankco-wh/", "fx=other_vendor_heater", [WALL, PHONE], None),
    ("other-heater-history", "a/tankco-wh/", "fx=other_vendor_heater&tab=history", [PHONE], None),
    ("two-custom-modes", "a/tankco-wh/", "fx=two_custom_modes", [WALL, PHONE], None),
    ("two-custom-modes-history", "a/tankco-wh/", "fx=two_custom_modes&tab=history", [PHONE], None),
    ("other-heater-readings", "a/tankco-wh/", "fx=other_vendor_heater", [WALL, PHONE],
     "document.querySelector('details.ha-more').open = true"),
    ("other-heater-overview", "", "fx=other_vendor_heater", [WALL, PHONE], None),
    ("minimal-hp", "a/minimal-hp/", "fx=minimal_heat_pump", [WALL, PHONE], None),
    ("minimal-hp-overview", "", "fx=minimal_heat_pump", [WALL, PHONE], None),
    ("heater-guest", "a/rheem-wh/", "fx=guest_heater&as=guest", [WALL, PHONE], None),
    ("heater-guest-history", "a/rheem-wh/", "fx=guest_heater&as=guest&tab=history", [PHONE], None),
]

SWEEP_PAGES = [("overview", "", "fx=sp_like"), ("heater", "a/rheem-wh/", "fx=sp_like"),
               ("hp1", "a/arctic-hp1/", "fx=sp_like"), ("hp2", "a/arctic-hp2/", "fx=incident_family_hidden_child"),
               ("changes", "a/rheem-wh/changes", "fx=sp_like"), ("details", "a/rheem-wh/details", "fx=sp_like"),
               ("stale", "", "fx=stale_offline")]
SWEEP_WIDTHS = sorted(set(list(range(601, 1921, 40)) + [900, 1399, 1400, 1600, 1920]))

CHECK = r"""
() => {
  const out = {page: [], boxes: [], small: []};
  const vw = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > vw + 1) out.page.push(document.documentElement.scrollWidth);
  const visible = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  for (const box of document.querySelectorAll('.ha-panel, .ha-card, .ha-summary, .ha-note')) {
    if (!visible(box)) continue;
    const b = box.getBoundingClientRect();
    for (const el of box.querySelectorAll('*')) {
      if (!visible(el) || el.closest('svg') && el.tagName.toLowerCase() !== 'svg') continue;
      const r = el.getBoundingClientRect();
      if (r.right > b.right + 1 || r.left < b.left - 1) {
        out.boxes.push((box.className + ' > ' + el.tagName + '.' + el.className + ' "' + (el.textContent || '').trim().slice(0, 40) + '"').slice(0, 160));
        break;
      }
    }
  }
  for (const el of document.querySelectorAll('main button, main .ha-btn, main .ha-chip, main [role=tab], main summary, main .ha-link, main .ha-back, main .ha-name')) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    const minW = el.matches('.ha-link, .ha-back, .ha-name, summary') ? 1 : 48;
    if (r.height < 47.5 || r.width < minW) out.small.push(el.tagName + '.' + el.className + ' "' + (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30) + '" ' + Math.round(r.width) + 'x' + Math.round(r.height));
  }
  return out;
}
"""


def url(path, query):
    return f"{BASE}{path}?{query}"


def main():
    failures, sweep = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, path, query, sizes, action in SHOTS:
            for w, h in sizes:
                ctx = browser.new_context(viewport={"width": w, "height": h})
                throttle = re.search(r"(?:^|&)throttle=([^&]+)", query)
                if throttle:  # the chart fetches are separate requests; this context's cookie reaches them
                    ctx.add_cookies([{"name": "shot_throttle", "value": throttle.group(1), "url": BASE}])
                page = ctx.new_page()
                errors = []
                page.on("console", lambda m, errors=errors: m.type == "error" and errors.append(m.text))
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                resp = page.goto(url(path, query), wait_until="networkidle")
                if resp is None or resp.status != 200:
                    errors.append(f"HTTP {resp.status if resp else '?'}")
                page.wait_for_timeout(300)
                if action:
                    try:
                        page.evaluate(action)
                    except Exception as e:  # a missing target is a finding, not a crash
                        errors.append(f"action: {e}".splitlines()[0])
                    page.wait_for_timeout(300)
                # The SDK shell scrolls inside <body> (html, body {height: 100%}), so full_page would stop at the
                # viewport: grow the viewport to the content instead.
                full = page.evaluate("Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
                if full > h:
                    page.set_viewport_size({"width": w, "height": full})
                    page.wait_for_timeout(250)
                page.screenshot(path=str(OUT / f"{name}-{w}.png"))
                if errors:
                    failures.append({"shot": f"{name}-{w}", "console": errors})
                ctx.close()
        for name, path, query in SWEEP_PAGES:
            for w in SWEEP_WIDTHS:
                ctx = browser.new_context(viewport={"width": w, "height": 900})
                page = ctx.new_page()
                errors = []
                page.on("console", lambda m, errors=errors: m.type == "error" and errors.append(m.text))
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                resp = page.goto(url(path, query), wait_until="networkidle")
                if resp is None or resp.status != 200:
                    errors.append(f"HTTP {resp.status if resp else '?'}")
                page.wait_for_timeout(200)
                res = page.evaluate(CHECK)
                if errors:
                    res["console"] = errors
                if any(res.get(k) for k in ("page", "boxes", "small", "console")):
                    sweep[f"{name}@{w}"] = res
                ctx.close()
        browser.close()
    report = {"shots": sum(len(s[3]) for s in SHOTS), "sweep_pages": len(SWEEP_PAGES), "sweep_widths": len(SWEEP_WIDTHS),
              "shot_console_errors": failures, "sweep_problems": sweep}
    (OUT / "sweep.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "sweep_problems"}, indent=1))
    print(f"sweep problems: {len(sweep)}")
    for k, v in list(sweep.items())[:40]:
        print(k, json.dumps(v)[:400])
    sys.exit(1 if failures or sweep else 0)


if __name__ == "__main__":
    main()
