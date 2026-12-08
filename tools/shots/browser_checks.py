"""Browser checks on the screenshot server (Playwright 1.49): what only a real page can show.

    python tools/shots/browser_checks.py http://127.0.0.1:8000/home_appliances/

Run on builder.mi next to the screenshots (not in app CI). Exits 1 on any failure.

- Revocation: history drawn, the visitor busy (a chart tapped, a mode staged, the how-to sheet open), then the
  "hub" refuses the history (``shot_deny`` cookie) or the visitor signs out (``shot_as=guest``): within one
  poll the SVG, the chart points and the readout are gone, without a reload.
- The stepper stages a value in metric and in imperial (no script error; the right unit on the value and on Set).
- The history budget: one chart request per page load on the wall, none on the phone until History opens, and
  none for a resize that keeps the width.
"""
import json
import re
import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/") + "/"
WALL, PHONE = {"width": 1920, "height": 1080}, {"width": 390, "height": 844}
POLL_MS = 5000
#: The chart endpoint: ``a/<key>/chart?...``.
CHART_URL = re.compile(r"/a/[^/]+/chart\?")

#: What counts as history data still on the page.
DATA_LEFT = r"""
() => ({
  svgs: document.querySelectorAll('.ha-chartbox svg, svg.ha-chart').length,
  points: Array.from(document.querySelectorAll('[data-points]')).filter(e => e.getAttribute('data-points') !== '[]').length,
  readout: Array.from(document.querySelectorAll('.ha-readout')).map(e => e.textContent.trim()).filter(Boolean).length,
  reading: document.querySelectorAll('.ha-reading, .ha-factgrid').length,
  noaccess: (document.querySelector('.ha-noaccess-line, .ha-noaccess') || {}).textContent || ''
})
"""


class Check:
    def __init__(self, browser, name, viewport, query):
        self.name, self.failures = name, []
        self.ctx = browser.new_context(viewport=viewport)
        self.page = self.ctx.new_page()
        self.errors, self.charts = [], []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: m.type == "error" and "status of 503" not in m.text and self.errors.append(m.text))
        self.page.on("request", lambda r: CHART_URL.search(r.url) and self.charts.append(r.url))
        self.page.goto(BASE + query, wait_until="networkidle")
        self.page.wait_for_timeout(400)

    def expect(self, ok, what):
        if not ok:
            self.failures.append(what)

    def data(self):
        return self.page.evaluate(DATA_LEFT)

    def cookie(self, name, value):
        # Replace the server's own cookie of that name: one added beside it (another path) would lose to it.
        self.ctx.clear_cookies(name=name)
        root = urlparse(BASE)
        self.ctx.add_cookies([{"name": name, "value": value, "url": f"{root.scheme}://{root.netloc}/"}])
        assert [c["value"] for c in self.ctx.cookies() if c["name"] == name] == [value]

    def close(self):
        self.page.unroute_all(behavior="ignoreErrors")  # a pending (stalled) route mustn't outlive its check
        if self.errors:
            self.failures.append(f"script errors: {self.errors[:3]}")
        self.ctx.close()
        return {"check": self.name, "ok": not self.failures, "failures": self.failures}


def busy(c):
    """Tap a chart (readout shows), stage a mode, open the how-to sheet: the states a reload used to wait for."""
    box = c.page.locator(".ha-chartbox .ha-svg svg").first.bounding_box()
    c.page.mouse.click(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.4)
    c.page.locator(".ha-seg button:not(.ha-reported):not([disabled])").first.click()
    c.page.locator("[data-ha-sheet]").first.click()
    d = c.data()
    c.expect(d["svgs"] > 0 and d["points"] > 0 and d["readout"] > 0, f"before: history not drawn and read: {d}")
    c.expect(not c.page.locator(".ha-sendrow").first.is_hidden(), "before: no staged change")
    c.expect(not c.page.locator("#ha-sheet").is_hidden(), "before: sheet not open")


def revoke_history(browser):
    c = Check(browser, "revoke history while busy (wall)", WALL, "a/rheem-wh/?fx=maintenance_due&as=admin")
    busy(c)
    c.cookie("shot_deny", "rheem-wh")
    c.page.wait_for_timeout(POLL_MS + 1500)
    d = c.data()
    c.expect(d["svgs"] == 0 and d["points"] == 0 and d["readout"] == 0, f"after: history still on the page: {d}")
    c.expect("This app can't read history." in d["noaccess"], f"after: no no-access line: {d}")
    c.page.screenshot(path="/out/noaccess-history-1920.png", full_page=False)
    return c.close()


def revoke_history_phone(browser):
    c = Check(browser, "revoke history, phone History tab", PHONE, "a/arctic-hp1/?fx=sp_like&as=admin&tab=history")
    c.expect(c.data()["svgs"] > 0, "before: no charts")
    c.cookie("shot_deny", "arctic-hp1")
    c.page.wait_for_timeout(POLL_MS + 1500)
    d = c.data()
    c.expect(d["svgs"] == 0 and d["points"] == 0, f"after: history still on the page: {d}")
    c.page.screenshot(path="/out/noaccess-history-390.png", full_page=False)
    return c.close()


def sign_out(browser):
    c = Check(browser, "sign out while busy (wall)", WALL, "a/rheem-wh/?fx=maintenance_due&as=admin")
    busy(c)
    c.cookie("shot_as", "guest")
    c.page.wait_for_timeout(POLL_MS + 1500)
    d = c.data()
    c.expect(d["svgs"] == 0 and d["points"] == 0 and d["readout"] == 0 and d["reading"] == 0,
             f"after sign-out: data still on the page: {d}")
    c.expect("You're signed out." in d["noaccess"], f"after sign-out: no signed-out state: {d}")
    c.expect(c.page.locator("#ha-sheet").count() == 0, "after sign-out: the how-to sheet is still there")
    c.page.screenshot(path="/out/noaccess-signedout-1920.png", full_page=False)
    return c.close()


def stepper(browser, fixture, unit, key="rheem-wh"):
    c = Check(browser, f"stepper stages a value ({fixture})", WALL, f"a/{key}/?fx={fixture}&as=admin")
    before = c.page.locator(".ha-stepper .ha-val").inner_text()
    up = c.page.locator('.ha-stepper [data-step-dir="1"]')
    c.expect(up.is_enabled(), "the + button is disabled in this fixture")
    up.click()
    c.page.wait_for_timeout(200)
    after = c.page.locator(".ha-stepper .ha-val").inner_text()
    send = c.page.locator("[data-ha-send]").inner_text()
    c.expect(after != before and after.endswith(unit), f"value didn't stage: {before!r} -> {after!r}")
    c.expect(send == f"Set to {after}", f"Set button reads {send!r}, value {after!r}")
    c.expect(not c.page.locator(".ha-sendrow").first.is_hidden(), "no Set/Cancel row")
    return c.close()


# -- review round 2: the shared guard on every page ---------------------------------------------------

def overview_sparklines(browser):
    c = Check(browser, "overview: revoking history drops that card's sparkline", WALL, "?fx=sp_like&as=admin")
    spark = '.ha-spark[data-guard-history="arctic-hp1"]'
    c.expect(c.page.locator(spark).count() > 0, "before: no sparkline for arctic-hp1")
    c.cookie("shot_deny", "arctic-hp1")
    c.page.wait_for_timeout(POLL_MS + 1500)
    c.expect(c.page.locator(spark).count() == 0, "after: the sparkline is still drawn")
    c.expect(c.page.locator('.ha-card[data-guard-read="arctic-hp1"]').count() == 1, "after: the card itself went")
    return c.close()


def phone_now_then_history(browser):
    c = Check(browser, "phone: revoke on Now, then open History", PHONE, "a/arctic-hp1/?fx=sp_like&as=admin")
    c.page.locator('[data-ha-tab="history"]').click()
    c.page.wait_for_timeout(1000)
    c.expect(c.data()["svgs"] > 0, "before: History didn't draw")
    c.page.locator('[data-ha-tab="now"]').click()
    c.cookie("shot_deny", "arctic-hp1")
    c.page.wait_for_timeout(POLL_MS + 1500)
    asked = len(c.charts)
    c.page.locator('[data-ha-tab="history"]').click()
    c.page.wait_for_timeout(1500)
    d = c.data()
    c.expect(d["svgs"] == 0 and d["points"] == 0, f"History still shows charts: {d}")
    c.expect(len(c.charts) == asked, f"opening History asked for {len(c.charts) - asked} charts after the denial")
    c.expect("This app can't read history." in d["noaccess"], f"no refused line: {d}")
    return c.close()


def admin_pages_sign_out(browser):
    out = []
    for page in ("changes", "details"):
        c = Check(browser, f"{page}: sign-out clears admin data", WALL, f"a/rheem-wh/{page}?fx=sp_like&as=admin")
        before = c.page.locator("main").inner_text()
        c.expect(len(before) > 40, f"before: {page} is empty")
        c.cookie("shot_as", "guest")
        c.page.wait_for_timeout(POLL_MS + 1500)
        after = c.page.locator("main").inner_text()
        c.expect("You're signed out." in after, f"after: no signed-out state: {after[:120]!r}")
        c.expect("Stefan" not in after and "Mechanical room" not in after, f"after: admin data left: {after[:200]!r}")
        out.append(c.close())
    return out


def budget(browser):
    out = []
    c = Check(browser, "one chart request per wall load, none for a same-width resize", WALL,
              "a/arctic-hp1/?fx=sp_like&as=admin")
    c.expect(len(c.charts) == 1, f"wall load made {len(c.charts)} chart requests")
    c.page.set_viewport_size({"width": 1910, "height": 1000})
    c.page.wait_for_timeout(800)
    c.expect(len(c.charts) == 1, f"a 10 px resize made {len(c.charts) - 1} more")
    out.append(c.close())
    c = Check(browser, "phone: no chart request until History opens", PHONE, "a/arctic-hp1/?fx=sp_like&as=admin")
    c.expect(len(c.charts) == 0, f"phone Now tab made {len(c.charts)} chart requests")
    c.page.locator('[data-ha-tab="history"]').click()
    c.page.wait_for_timeout(1000)
    c.expect(len(c.charts) == 1, f"opening History made {len(c.charts)} chart requests")
    c.expect(c.data()["svgs"] > 0, "History opened but no chart drawn")
    out.append(c.close())
    return out


# -- review round 3: access checks never spend the data budget; unverified is never a pass ------------

DEADLINE_S = 30
GONE = """k => !document.querySelector('.ha-spark[data-guard-history="' + k + '"] svg')"""


def round_robin_revoke(browser):
    """SDK 0.66 interim path (no projection flag): two overviews of eight cards keep spending the history
    budget, and a late card's History is revoked. It must clear within the deadline, not stay up forever."""
    q = "?fx=many_cards&as=admin&interim=1"
    c = Check(browser, "interim: a revoked late card clears while earlier cards use the budget", WALL, q)
    other = Check(browser, "(the second page spending the budget)", WALL, q)
    c.expect(c.page.locator('.ha-spark[data-guard-history="hp-8"] svg').count() == 1, "before: no hp-8 sparkline")
    c.cookie("shot_deny", "hp-8")
    other.cookie("shot_deny", "hp-8")
    try:
        c.page.wait_for_function(GONE, arg="hp-8", timeout=(DEADLINE_S + 2 * POLL_MS / 1000 + 3) * 1000)
    except Exception:
        c.expect(False, "hp-8's sparkline was still drawn past the deadline")
    kept = c.page.evaluate("""() => ['hp-1','hp-2','hp-3'].filter(
        k => document.querySelector('.ha-spark[data-guard-history="' + k + '"] svg')).length""")
    c.expect(kept == 3, f"the unrevoked cards should still show their sparklines, {kept}/3 do")
    other.close()
    return c.close()


def null_is_never_a_pass(browser):
    """The hub answers, but never says yes for one key (null, as a throttled probe does): that key's data goes
    at the deadline, while the keys it does confirm stay."""
    c = Check(browser, "null history for one key clears it at the deadline", WALL, "?fx=sp_like&as=admin")

    def rewrite(route):
        try:
            body = route.fetch().json()
        except Exception:  # the check is closing
            return
        for k, v in (body.get("access") or {}).items():
            if k == "arctic-hp1" and "history" in v:
                v["history"] = None
        route.fulfill(json=body)

    c.page.route(re.compile(r"/api/rev(\?|$)"), rewrite)
    c.page.evaluate("document.querySelector('main.ha-app').setAttribute('data-guard-deadline', '8000')")
    c.page.wait_for_timeout(8000 + 2 * POLL_MS + 1000)
    st = c.page.evaluate("() => window.haGuard.stale")
    c.expect(st.get("h:arctic-hp1") is True, f"a null answer counted as verified: stale={st}")
    c.expect(c.page.evaluate(GONE, "arctic-hp1"), "arctic-hp1's sparkline is still drawn")
    c.expect(not st.get("h:rheem-wh"), f"a confirmed key was cleared too: {st}")
    c.page.screenshot(path="/out/checking-overview-1920.png", full_page=False)
    return c.close()


# -- review round 4: the deadline never waits on a fetch, and admin-only content expires too ------------

SHORT = 8000  # ms: the page's 30 s deadline, shortened for the check; still past one poll (5 s) plus its answer
LEFT_ON_OVERVIEW = """() => ({
  sparks: document.querySelectorAll('.ha-spark svg').length,
  cards: Array.from(document.querySelectorAll('.ha-card')).filter(c => !c.querySelector('.ha-checking-line')).length,
  hubinc: document.querySelectorAll('.ha-hubinc').length,
  summary: document.querySelectorAll('.ha-summary').length,
  hubdown: !!document.querySelector('.ha-hubdown'),
  text: (document.querySelector('main') || {}).innerText || ''
})"""


def _shorten(c):
    c.page.evaluate(f"document.querySelector('main.ha-app').setAttribute('data-guard-deadline', '{SHORT}')")


def _expect_cleared(c, label):
    before = c.page.evaluate(LEFT_ON_OVERVIEW)
    c.expect(before["hubinc"] == 1 and before["sparks"] > 0 and before["cards"] > 0, f"{label} before: {before}")
    return before


def stalled_poll(browser):
    """The rev poll never comes back: the data and the admin-only hub incident still go by the deadline."""
    c = Check(browser, "stalled poll: appliance and admin data clear by the deadline", WALL, "?fx=hub_incident&as=admin")
    _expect_cleared(c, "stalled")
    c.page.route(re.compile(r"/api/rev(\?|$)"), lambda route: None)  # never fulfilled
    _shorten(c)
    c.page.wait_for_timeout(SHORT + POLL_MS)
    d = c.page.evaluate(LEFT_ON_OVERVIEW)
    c.expect(d["sparks"] == 0 and d["cards"] == 0 and d["hubinc"] == 0 and d["summary"] == 0, f"after: data left: {d}")
    c.expect("Couldn't load just now." in d["text"], f"after: no checking state: {d['text'][:160]!r}")
    return c.close()


def sustained_503(browser):
    c = Check(browser, "sustained 503: appliance and admin data clear by the deadline", WALL, "?fx=hub_incident&as=admin")
    _expect_cleared(c, "503")
    c.page.route(re.compile(r"/api/rev(\?|$)"), lambda route: route.fulfill(status=503, body="busy"))
    _shorten(c)
    c.page.wait_for_timeout(SHORT + POLL_MS + 1000)
    d = c.page.evaluate(LEFT_ON_OVERVIEW)
    c.expect(d["sparks"] == 0 and d["cards"] == 0 and d["hubinc"] == 0 and d["summary"] == 0, f"after: data left: {d}")
    c.expect(d["hubdown"], "after: the hub-down note isn't up beside the cleared data")
    c.page.screenshot(path="/out/hubdown-503-overview-1920.png", full_page=False)
    return c.close()


def unreachable_never_renews(browser):
    """Round 5: the app serves a cached view while the hub is away, and that answer keeps a non-null rev. It
    must renew nothing, so the admin-only hub incident and the appliance data still go by the deadline."""
    c = Check(browser, "cached unreachable answers renew nothing: incident and data clear by the deadline", WALL,
              "?fx=hub_incident&as=admin")
    _expect_cleared(c, "unreachable")

    def cached(route):
        try:
            resp = route.fetch()
            body = resp.json()
        except Exception:  # the check is closing
            return
        body["unreachable"] = True  # a cached view: same rev, same (old) access flags
        try:
            route.fulfill(response=resp, json=body)
        except Exception:
            pass
    c.page.route(re.compile(r"/api/rev(\?|$)"), cached)
    _shorten(c)
    c.page.wait_for_timeout(SHORT + POLL_MS + 1000)
    d = c.page.evaluate(LEFT_ON_OVERVIEW)
    c.expect(d["hubinc"] == 0 and d["summary"] == 0, f"after: admin content left: {d}")
    c.expect(d["sparks"] == 0 and d["cards"] == 0, f"after: appliance data left: {d}")
    c.expect(d["hubdown"], "after: the hub-down note isn't up beside the cleared data")
    c.expect("Couldn't load just now." in d["text"], f"after: no checking state: {d['text'][:160]!r}")
    return c.close()


NO_CHANGES = "No changes from the hub yet."


def hub_down_past_deadline(browser):
    """The app keeps a cached view while the hub is away. Before the deadline the page shows what it has, and
    the changes card says it couldn't ask (ux r7); past it nothing cached is vouched for, so the data goes and
    the hub-down note stays up (lead ruling, ux §3.14)."""
    out = []
    for name, query, vp in (("overview-1920", "?fx=hub_unreachable&as=admin", WALL),
                            ("detail-1920", "a/arctic-hp1/?fx=hub_unreachable&as=admin", WALL),
                            ("detail-390", "a/arctic-hp1/?fx=hub_unreachable&as=admin&tab=history", PHONE),
                            ("changes-390", "a/arctic-hp1/?fx=hub_unreachable&as=admin&tab=changes", PHONE),
                            ("allchanges-1920", "a/arctic-hp1/changes?fx=hub_unreachable&as=admin", WALL),
                            ("details-1920", "a/arctic-hp1/details?fx=hub_unreachable&as=admin", WALL)):
        c = Check(browser, f"hub down past the deadline ({name})", vp, query)
        if name.startswith(("detail-1920", "changes", "allchanges")):
            text = c.page.locator("main").inner_text()
            c.expect(NO_CHANGES not in text, "before the deadline: claims no changes while the hub can't be asked")
            c.expect(c.page.locator("[data-ha-nochanges]").first.inner_text() == "Couldn't load just now.",
                     "before the deadline: the changes line doesn't say it couldn't load")
            c.page.locator("[data-ha-nochanges]").first.scroll_into_view_if_needed()  # the app scrolls inside main
            c.page.screenshot(path=f"/out/hubdown-cached-{name}.png", full_page=False)
        _shorten(c)
        c.page.wait_for_timeout(SHORT + POLL_MS)
        d = c.data()
        c.expect(d["svgs"] == 0 and d["points"] == 0, f"history still drawn: {d}")
        c.expect(c.page.locator(".ha-hubdown").count() == 1, "no hub-down note")
        text = c.page.locator("main").inner_text()
        c.expect(NO_CHANGES not in text, "past the deadline: claims no changes")
        c.expect("Couldn't load just now." in text, f"past the deadline: no checking state: {text[:160]!r}")
        left = c.page.evaluate(LEFT_ON_OVERVIEW)
        c.expect(left["cards"] == 0 and left["sparks"] == 0 and left["hubinc"] == 0, f"cached data left: {left}")
        back = c.page.evaluate("""() => { const b = document.querySelector("main a.ha-back"), n = document.querySelector(".ha-hubdown");
            if (!b) return null; const r = b.getBoundingClientRect();
            return {text: b.innerText.trim(), h: r.height, above: !!n && r.bottom <= n.getBoundingClientRect().top + 1,
                    href: b.getAttribute("href")}; }""")
        want = None if name.startswith("overview") else ("‹ All appliances", "/home_appliances")
        if want is None:
            c.expect(back is None, f"the cleared overview has a back link: {back}")
        else:
            c.expect(back and back["text"] == want[0] and back["h"] >= 48 and back["above"]
                     and back["href"].rstrip("/").endswith(want[1]), f"no way back on the cleared {name}: {back}")
            # reviewer r7: the kept link must name no appliance (its read access expired).
            c.expect(not any(leak in back["text"] + back["href"] for leak in ("arctic-hp1", "Heat pump 1")),
                     f"the cleared {name}'s back link names the appliance: {back}")
        c.expect("Heat pump 1" not in text, f"the cleared {name} still names the appliance")
        c.page.screenshot(path=f"/out/hubdown-past30-{name}.png", full_page=False)
        out.append(c.close())
    return out

def main():
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        results += [revoke_history(browser), revoke_history_phone(browser), sign_out(browser),
                    stepper(browser, "maintenance_due", "°C"), stepper(browser, "imperial", "°F"),
                    stepper(browser, "other_vendor_heater", "°F", "tankco-wh"),
                    overview_sparklines(browser), phone_now_then_history(browser)]
        results += admin_pages_sign_out(browser)
        results += budget(browser)
        results += [round_robin_revoke(browser), null_is_never_a_pass(browser)]
        results += [stalled_poll(browser), sustained_503(browser), unreachable_never_renews(browser)]
        results += hub_down_past_deadline(browser)
        browser.close()
    for r in results:
        print(("PASS " if r["ok"] else "FAIL ") + r["check"] + ("" if r["ok"] else " :: " + json.dumps(r["failures"])))
    sys.exit(0 if all(r["ok"] for r in results) else 1)


if __name__ == "__main__":
    main()
