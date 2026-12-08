"""App tests (plan §6.3, M8b-1): every page over every fixture, both roles, words and guest rules.

Views are called directly with ``request.user``/``bdh_fixture``/``bdh_now`` set, so the same tests run
under ``tests_settings`` and inside the hub (app-ci), whatever URL prefix the hub mounts the app at.
"""
import html
import json
import math
import pathlib
import re
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

from bdh_sdk import ADMIN, GUEST
from bdh_sdk import units as hub_units
from bdh_sdk.plugins import valid_permission
from bdh_sdk.testing import assert_plugin_importable
from django.http import Http404
from django.urls import reverse
from django.test import RequestFactory, SimpleTestCase, override_settings

from home_appliances import charts, homepage, hubdata, labels, present, views
from home_appliances.plugin import spec

TZ = ZoneInfo("America/Vancouver")
NOW = datetime(2026, 12, 8, 10, 27, tzinfo=TZ)
ADMIN_USER = SimpleNamespace(is_authenticated=True, is_active=True, is_staff=True, username="admin", pk=1, id=1)
GUEST_USER = SimpleNamespace(is_authenticated=False, is_active=False, is_staff=False, username="", pk=None, id=None)
#: Words that mean a value or key leaked to the screen.
LEAKS = re.compile(r"\b(None|null|undefined|NaN|True|False|nan)\b")
SENSOR_KEYS = sorted({s for t in labels.SENSOR_LABELS.values() for s in t if "_" in s}, key=len, reverse=True)

class SessionRequestFactory(RequestFactory):
    """Requests with a session, as a real one has after SessionMiddleware. app-ci runs these tests under the
    hub's settings too, whose context processors read ``request.session`` on every render."""

    def request(self, **request):
        from django.contrib.sessions.backends.signed_cookies import SessionStore

        req = super().request(**request)
        req.session = SessionStore()
        return req


def app_main(body):
    """The app's own ``<main class="ha-app">`` element, without the shell around it (SDK or hub base.html)."""
    m = re.search(r'(?s)<main class="ha-app[ "].*</main>', body)
    assert m, "no <main class=\"ha-app\"> on the page"
    return m.group(0)


def visible_text(body):
    """What a person can read: tag text plus the how-to templates; no attributes, scripts or styles."""
    body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", body)
    body = re.sub(r"(?s)<!--.*?-->", " ", body)
    body = re.sub(r"(?s)<[^>]+>", " ", body)
    return re.sub(r"\s+", " ", html.unescape(body))


def reported(contract):
    """Values for every sensor the charts of ``contract`` draw: the app asks the hub only for reported ones."""
    names = {s for c in charts.CHARTS.get(contract, ()) for names, _ in c.get("lines", ()) for s in names}
    names |= {c["band"] for c in charts.CHARTS.get(contract, ()) if c.get("band")}
    return {s: {"value": 1.0, "at": NOW} for s in names}


class Pages(SimpleTestCase):
    factory = SessionRequestFactory()

    def call(self, view, fixture, role=ADMIN, *args, method="get", data=None, now=NOW, **query):
        path = "/"
        if method == "get":
            request = self.factory.get(path, query)
        else:
            request = self.factory.post(path, data=json.dumps(data or {}), content_type="application/json")
        request.user = ADMIN_USER if role == ADMIN else GUEST_USER
        request.bdh_fixture, request.bdh_now = fixture, now
        request._dont_enforce_csrf_checks = True
        return view(request, *args)

    def page(self, view, fixture, role=ADMIN, *args, **query):
        resp = self.call(view, fixture, role, *args, **query)
        self.assertEqual(resp.status_code, 200, f"{view.__name__} {fixture} {role}")
        return resp.content.decode()

    def keys(self, fixture, role=ADMIN):
        try:
            view = hubdata.FixtureHub(fixture, now=NOW).view(role)
        except hubdata.HubUnavailable:
            return []
        return [a["key"] for a in view["appliances"]]

    def assert_clean(self, body, where):
        text = visible_text(body)
        m = LEAKS.search(text)
        self.assertIsNone(m, f"{where}: a raw value on screen: …{text[max(0, (m.start() if m else 0) - 60):(m.end() if m else 0) + 20]}…")
        for key in SENSOR_KEYS:
            self.assertNotIn(key, text, f"{where}: sensor key {key!r} on screen")
        # The app's own markup only: under the hub's settings (app-ci) the page sits in the hub's base.html,
        # whose navbar links to /settings itself.
        self.assertNotRegex(app_main(body), r'href="/(settings|appliances)\b', f"{where}: a raw hub link (use data-bdh-nav)")
        self.assertNotIn("{{", text, where)
        self.assertNotIn("{%", text, where)

    # -- every page, every fixture, both roles ----------------------------------------------------------
    def test_every_fixture_renders_clean_for_both_roles(self):
        names = hubdata.fixture_names()
        self.assertGreaterEqual(len(names), 20)
        for name in names:
            for role in (ADMIN, GUEST):
                with self.subTest(fixture=name, role=role):
                    self.assert_clean(self.page(views.index, name, role), f"index {name} {role}")
                    for key in self.keys(name, role):
                        for tab in ("now", "history"):
                            self.assert_clean(self.page(views.detail, name, role, key, tab=tab, range="7d"),
                                              f"detail {name} {key} {role}")
                        if role == ADMIN:
                            self.assert_clean(self.page(views.changes, name, role, key), f"changes {name} {key}")
                            self.assert_clean(self.page(views.details, name, role, key), f"details {name} {key}")

    def test_night_theme_follows_hub_time(self):
        def body_class(body):
            # The <body> class the app's template sets (the hub's base.html, under app-ci, mentions theme-night
            # in its own script, so the whole page can't be searched).
            return re.search(r'<body class="([^"]*)"', body).group(1).split()

        self.assertNotIn("theme-night", body_class(self.page(views.index, "sp_like")))
        self.assertIn("theme-night", body_class(self.page(views.index, "sp_like", now=NOW.replace(hour=20, minute=10))))

    # -- guests ---------------------------------------------------------------------------------------
    def test_guest_never_sees_an_unshared_heater_or_admin_parts(self):
        body = self.page(views.index, "sp_like", GUEST)
        text = visible_text(body)
        self.assertNotIn("Water heater", text)
        for word in ("Settings →", "Acknowledge", "How-to", "Recent changes", "About"):
            self.assertNotIn(word, text)
        self.assertNotIn("Water flow is lower", text, "guests get the guest-safe headline, never the hub's text")
        with self.assertRaises(Http404):
            self.call(views.detail, "sp_like", GUEST, "rheem-wh")

    def test_guest_sees_history_of_shared_appliances(self):
        body = self.page(views.detail, "guest_shared", GUEST, "arctic-hp1", tab="history")
        self.assertIn('data-tab="history"', body)
        self.assertIn('data-chart="water"', body)
        self.assertNotIn("Recent changes", visible_text(body))
        self.assertNotIn("About", visible_text(body))
        out = json.loads(self.call(views.chart, "guest_shared", GUEST, "arctic-hp1", range="24h", w="900").content)
        self.assertTrue(any(c["svg"].startswith("<svg") for c in out["charts"]))

    def test_guest_admin_pages_are_404(self):
        for view in (views.changes, views.details):
            with self.subTest(view=view.__name__), self.assertRaises(Http404):
                self.call(view, "sp_like", GUEST, "arctic-hp1")

    def test_guest_controls_are_hidden_not_disabled(self):
        body = self.page(views.detail, "control_off_admin", ADMIN, "rheem-wh")
        self.assertIn("Control is off.", visible_text(body))
        self.assertEqual(self.keys("control_off_admin", GUEST), [])
        lights = self.page(views.detail, "sp_like", GUEST, "govee-deck")
        self.assertIn("Turn off", visible_text(lights))
        self.assertNotIn(" disabled", lights.split('aria-label="Controls"')[1].split("</section>")[0])

    def test_guest_sees_a_shared_heater_but_never_gets_its_controls(self):
        """Lead ruling: guests SEE a shared normal-sensitivity heater (overview, detail, History) but get no
        control markup, even with every control marked for guests (the hub's water_heater/1 hard rule)."""
        view = hubdata.FixtureHub("guest_heater", now=NOW).view(GUEST)
        heater = present.find(view, "rheem-wh")
        self.assertIsNotNone(heater, "a shared heater is in the guest view")
        self.assertEqual(heater["controls"], {})
        self.assertIn("Water heater", visible_text(self.page(views.index, "guest_heater", GUEST)))
        for tab in ("now", "history"):
            body = self.page(views.detail, "guest_heater", GUEST, "rheem-wh", tab=tab)
            for marker in ("ha-controls", "data-ha-act", "data-ha-force", "data-step-dir", "data-ha-send",
                           'role="radiogroup" aria-labelledby="ha-l-mode"'):
                self.assertNotIn(marker, body, f"{tab}: control markup {marker!r} for a guest")
            self.assertNotIn("Clean the air filter", visible_text(body), "no incident text for guests")
        out = json.loads(self.call(views.chart, "guest_heater", GUEST, "rheem-wh", range="24h", w="900").content)
        self.assertTrue(out["charts"][0]["svg"].startswith("<svg"), "guests get the heater's History")
        # An extension of water_heater/1 is held to the same rule.
        ext = dict(heater, type="acme.water_heater/1", extends="water_heater/1", guest_shared=True,
                   controls={"mode": {"guest": True}}, sensitivity="normal")
        self.assertEqual(hubdata.guest_projection({"appliances": [ext], "now": NOW})["appliances"][0]["controls"], {})
        # The lights keep their guest controls: the rule is the heater's, not every type's.
        lights = self.page(views.detail, "guest_heater", GUEST, "govee-deck")
        self.assertIn("data-ha-act", lights)

    def test_about_says_how_a_heater_is_shared(self):
        hub = hubdata.FixtureHub("guest_heater", now=NOW)
        view = hub.view(ADMIN)
        text = visible_text(self.page(views.detail, "guest_heater", ADMIN, "rheem-wh"))
        self.assertIn("Shown to guests. They can't change it.", text)
        self.assertNotIn("never shared", text)
        self.assertIn("Not shown to guests.", visible_text(self.page(views.detail, "sp_like", ADMIN, "rheem-wh")))
        sensitive = dict(present.find(view, "rheem-wh"), sensitivity="sensitive")
        self.assertEqual(present.about(sensitive, view, TZ, ADMIN)["lines"][-1]["text"],
                         "Not shown to guests: it's marked sensitive.")

    def test_guest_empty_state(self):
        text = visible_text(self.page(views.index, "guest_nothing", GUEST))
        self.assertIn("No appliances are shared with guests.", text)

    # -- states and words ---------------------------------------------------------------------------------
    def test_admin_empty_state(self):
        body = self.page(views.index, "empty_admin")
        self.assertIn("No appliances yet.", visible_text(body))
        self.assertIn('data-bdh-nav="hub_settings_connectors"', body)

    def test_connector_states_have_words_and_links(self):
        cases = {
            "no_connector_since": ("No connector", "No connector since Nov 29."),
            "mapping_error": ("Not set up", "Two readings are mapped to Tank (top). Pick one."),
            "being_removed": ("Being removed", "Being removed. The hub keeps trying."),
            "found_one": ("Arctic found 1 more appliance.", "Review it in Settings → Connectors ›"),
            "stale_offline": ("Not updating · Last reading", "The Arctic connector isn't running."),
            "hub_unreachable": ("Can't reach the hub right now. Trying again.", "Heat pump 1"),
            "hub_down": ("Can't reach the hub right now.", "This page keeps trying by itself.", "Try now"),
            "hub_incident": ("Appliance history isn't saving", "Problem"),
        }
        for name, words in cases.items():
            with self.subTest(fixture=name):
                text = visible_text(self.page(views.index, name))
                for w in words:
                    self.assertIn(w, text)

    def test_detail_states(self):
        cases = {
            ("incident_family_hidden_child", "arctic-hp2"): ["Since 8:57 AM · 1 more alert about this on the hub ›",
                                                              "How-to"],
            ("incident_history_only", "arctic-hp1"): ["History is missing for 2 hours", "Acknowledge"],
            ("incident_acked", "arctic-hp2"): ["Acknowledged 9:57 AM by Stefan"],
            ("maintenance_due", "rheem-wh"): ["Maintenance", "Clean the air filter", "Due since Dec 1"],
            ("override_active", "rheem-wh"): ["Changed at the heater to Electric at 9:47 AM.", "Set back to Eco",
                                              "Keep Electric"],
            ("cap_reached", "rheem-wh"): ["Limit reached · next mode change at 1:27 PM"],
            ("control_stopped", "rheem-wh"): ["The Rheem connector isn't running.", "Settings → Apps ›"],
            ("sp_like", "rheem-wh"): ["3 of 4 mode changes left today", "Send anyway", "Not shown to guests",
                                      "Recent changes", "Rheem ProTerra 50 gal", "Mode changed at the heater"],
            ("sp_like", "petkit-cat"): ["Feeding, schedules and portions are in PetKit ›", "Food", "7:30 AM"],
            ("imperial", "rheem-wh"): ["°F"],
        }
        for (name, key), words in cases.items():
            with self.subTest(fixture=name, key=key):
                text = visible_text(self.page(views.detail, name, ADMIN, key))
                for w in words:
                    self.assertIn(w, text)
        self.assertNotIn("°C", visible_text(self.page(views.detail, "imperial", ADMIN, "rheem-wh")))

    def test_reported_mode_stays_marked_when_control_is_off(self):
        """Defect 4 (today's hub page): with control off the reported mode lost its highlight."""
        for name in ("control_off_admin", "control_stopped", "cap_reached", "sp_like"):
            with self.subTest(fixture=name):
                body = self.page(views.detail, name, ADMIN, "rheem-wh")
                seg = body.split('role="radiogroup" aria-labelledby="ha-l-mode"')[1].split("</div>")[0]
                checked = re.findall(r'aria-checked="true"[^>]*class="ha-reported"', seg)
                self.assertEqual(len(checked), 1, seg)

    def test_no_event_data_or_raw_keys_in_recent_events(self):
        view = hubdata.FixtureHub("sp_like", now=NOW)
        view.raw["appliances"][0]["recent_events"].append(
            {"at": "-1m", "label": "Fault", "data": {"fault_codes": ["E07"], "raw": "x"}})
        a = view.view(ADMIN)["appliances"][0]
        events = present.about(a, view.view(ADMIN), TZ, ADMIN)["events"]
        self.assertNotIn("raw", json.dumps(events))
        self.assertNotIn("fault_codes", json.dumps(events))

    def test_cards_sort_worst_first_and_summary_says_it(self):
        ov = present.overview(hubdata.FixtureHub("sp_like", now=NOW).view(ADMIN), ADMIN)
        self.assertEqual([c["verdict"] for c in ov["cards"]][:2], ["check", "check"])
        self.assertEqual(ov["summary"]["big"], "2 appliances need a look")

    def test_summary_accounts_for_every_appliance_it_counts(self):
        """The sub-line names each appliance the headline counts, or says how many more there are."""
        for name in hubdata.fixture_names():
            for role in (ADMIN, GUEST):
                try:
                    view = hubdata.FixtureHub(name, now=NOW).view(role)
                except hubdata.HubUnavailable:
                    continue
                if not view or view.get("unreachable"):
                    continue
                ov = present.overview(view, role)
                s = ov["summary"]
                bad = [c for c in ov["cards"] if c["verdict"] != "good"]
                with self.subTest(fixture=name, role=role):
                    if not bad:
                        continue
                    named = [c for c in bad if (f"{c['name']}:" if role == ADMIN else c["name"]) in s["sub"]]
                    more = re.search(r"(?:And|and) (\d+) more\.", s["sub"])
                    self.assertEqual(len(named) + (int(more.group(1)) if more else 0), len(bad), s["sub"])

    def test_no_calm_banner_or_tile_while_a_hub_incident_is_open(self):
        for name in hubdata.fixture_names():
            try:
                view = hubdata.FixtureHub(name, now=NOW).view(ADMIN)
            except hubdata.HubUnavailable:
                continue
            if not view or view.get("unreachable") or not present.open_hub_incidents(view, ADMIN):
                continue
            with self.subTest(fixture=name):
                s = present.overview(view, ADMIN)["summary"]
                self.assertNotIn("Everything", s["big"] + s["sub"])
                self.assertNotEqual(present.tile_line(view, ADMIN)[0], "All good")
        # Guests never see hub incidents, so they don't change the guest's words.
        g = present.overview(hubdata.FixtureHub("hub_incident", now=NOW).view(GUEST), GUEST)
        self.assertEqual(g["hub_incidents"], [])

    # -- the tile (Q1: no false calm for an admin) ---------------------------------------------------
    def test_tile_lines_per_role(self):
        cases = {
            ("sp_like", ADMIN): "2 need a look", ("sp_like", GUEST): "2 need a look",
            ("urgent_unshared", ADMIN): "Water heater: urgent", ("urgent_unshared", GUEST): "All good",
            ("maintenance_due", ADMIN): "Water heater: maintenance due",
            ("empty_admin", ADMIN): "No appliances yet", ("guest_nothing", GUEST): "Nothing shared",
            ("hub_unreachable", ADMIN): "Can't check right now", ("hub_down", GUEST): "Can't check right now",
            ("stale_offline", ADMIN): "2 need a look",
            ("hub_incident", ADMIN): "Hub: problem", ("hub_incident", GUEST): "All good",
        }
        for (name, role), line in cases.items():
            with self.subTest(fixture=name, role=role), override_settings(BDH_APPLIANCES_FIXTURE=name):
                st = homepage.status(mode=role)
                self.assertEqual(st.text, line)
                if line == "Can't check right now":
                    self.assertFalse(st.fresh)

    def test_tile_never_says_all_good_when_anything_is_stale(self):
        view = hubdata.FixtureHub("stale_offline", now=NOW).view(ADMIN)
        for role in (ADMIN,):
            self.assertNotEqual(present.tile_line(view, role)[0], "All good")
        self.assertEqual(present.tile_line(None, ADMIN), ("Can't check right now", "warn"))

    # -- writes and JSON -------------------------------------------------------------------------------
    def test_writes_answer_not_yet_and_change_nothing(self):
        resp = self.call(views.action, "sp_like", ADMIN, method="post", data={"op": "command", "key": "rheem-wh",
                                                                             "control": "mode", "value": "eco"})
        self.assertEqual(resp.status_code, 501)
        self.assertIn("isn't installed yet", json.loads(resp.content)["error"])
        resp = self.call(views.details, "sp_like", ADMIN, "rheem-wh", method="post", data={})
        self.assertIn("isn't installed yet", visible_text(resp.content.decode()))

    def test_chart_json(self):
        for key, cid in (("arctic-hp1", "water"), ("rheem-wh", "tank"), ("govee-deck", "light"), ("petkit-cat", "feeds")):
            for rng in ("24h", "7d", "30d"):
                with self.subTest(key=key, range=rng):
                    resp = self.call(views.chart, "sp_like", ADMIN, key, id=cid, range=rng, w="390", phone="1")
                    self.assertEqual(resp.status_code, 200)
                    out = json.loads(resp.content)
                    self.assertTrue(out["svg"].startswith("<svg"))
                    self.assertEqual([c["id"] for c in out["charts"]], [cid], "id asks for one chart (budget)")
                    whole = json.loads(self.call(views.chart, "sp_like", ADMIN, key, range=rng, w="900").content)
                    self.assertEqual({c["id"] for c in whole["charts"]}, {c["id"] for c in charts.CHARTS[
                        present._base_type(present.find(hubdata.FixtureHub("sp_like", now=NOW).view(ADMIN), key))]})
                    self.assertTrue(all({"x", "t"} <= set(p) for p in out["points"]))
        self.assertEqual(self.call(views.chart, "sp_like", ADMIN, "arctic-hp1", id="water", range="1y").status_code, 400)
        with self.assertRaises(Http404):
            self.call(views.chart, "sp_like", ADMIN, "arctic-hp1", id="nope")
        with self.assertRaises(Http404):
            self.call(views.chart, "sp_like", GUEST, "rheem-wh", id="tank")

    def test_rev(self):
        self.assertEqual(json.loads(self.call(views.rev, "sp_like").content)["rev"], 41)
        self.assertTrue(json.loads(self.call(views.rev, "hub_down").content)["unreachable"])

    # -- review round 1 ---------------------------------------------------------------------------------
    def denied(self, view, fixture, role, *args, deny=(), **query):
        request = self.factory.get("/", query)
        request.user = ADMIN_USER if role == ADMIN else GUEST_USER
        request.bdh_fixture, request.bdh_now, request.bdh_deny_history = fixture, NOW, frozenset(deny)
        return view(request, *args)

    def test_a_family_with_a_child_only_on_the_hub_is_never_ackable(self):
        """F1 hidden-child: no Acknowledge (the hub would refuse it), but the line to the hub's Alerts stays."""
        body = self.page(views.detail, "incident_family_hidden_child", ADMIN, "arctic-hp2")
        self.assertNotIn('data-ha-act="incident_ack"', body)
        self.assertNotIn("Acknowledge", visible_text(body))
        self.assertIn("1 more alert about this on the hub", visible_text(body))
        # Even if the hub said ackable, a hidden child keeps it off (the app never offers what the hub refuses).
        hub = hubdata.FixtureHub("incident_family_hidden_child", now=NOW)
        hub.raw["appliances"][0]["incidents"][0]["ackable"] = True
        a = hub.view(ADMIN)["appliances"][0]
        self.assertFalse(present.detail(a, hub.view(ADMIN), ADMIN)["incidents"][0]["ackable"])

    def test_a_family_the_app_fully_sees_and_a_childless_history_incident_are_ackable(self):
        """The opposite cases: every child visible, and the childless HISTORY incident (plan v4)."""
        for fixture, key in (("sp_like", "arctic-hp2"), ("incident_history_only", "arctic-hp1")):
            with self.subTest(fixture=fixture):
                body = self.page(views.detail, fixture, ADMIN, key)
                self.assertIn('data-ha-act="incident_ack"', body)
                self.assertNotIn("more alert about this on the hub", visible_text(body))

    def test_refused_history_is_a_403_and_draws_nothing(self):
        resp = self.denied(views.chart, "sp_like", ADMIN, "arctic-hp1", deny=["arctic-hp1"], range="24h", w="900")
        self.assertEqual(resp.status_code, 403)
        body = json.loads(resp.content)
        self.assertEqual(body["state"], "no_access")
        self.assertNotIn("svg", json.dumps(body))
        one = self.denied(views.chart, "sp_like", ADMIN, "arctic-hp1", deny=["arctic-hp1"], id="water", range="24h")
        self.assertEqual(one.status_code, 403)
        page = self.denied(views.detail, "sp_like", ADMIN, "arctic-hp1", deny=["arctic-hp1"]).content.decode()
        self.assertIn("This app can't read history. Allow it in Settings → Apps → Appliances ›", visible_text(page))
        self.assertNotIn("data-chart=", page)
        self.assertNotIn("data-ha-range=", page)  # no range chips for history that isn't there (as the JS denial does)

    def test_rev_reports_role_and_access(self):
        def rev(fixture, role, keys="", h="", deny=()):
            q = {k: v for k, v in (("keys", keys), ("h", h)) if v}
            return json.loads(self.denied(views.rev, fixture, role, deny=deny, **q).content)
        self.assertEqual(rev("sp_like", ADMIN)["role"], ADMIN)
        self.assertEqual(rev("sp_like", GUEST)["role"], GUEST)
        self.assertEqual(rev("sp_like", ADMIN, "arctic-hp1", "arctic-hp1")["access"],
                         {"arctic-hp1": {"read": True, "history": True}})
        # Several keys at once (the overview's cards and sparklines), each answered on its own.
        both = rev("sp_like", ADMIN, "arctic-hp1,rheem-wh", "arctic-hp1,rheem-wh", deny=["rheem-wh"])["access"]
        self.assertEqual(both, {"arctic-hp1": {"read": True, "history": True},
                                "rheem-wh": {"read": True, "history": False}})
        self.assertNotIn("history", rev("sp_like", ADMIN, "arctic-hp1")["access"]["arctic-hp1"],
                         "no history check for a key that registered no history")
        # Sharing revoked or never there: the appliance left the guest's view.
        self.assertEqual(rev("sp_like", GUEST, "rheem-wh", "rheem-wh")["access"],
                         {"rheem-wh": {"read": False, "history": False}})

    # -- review round 3: an access check never spends the data budget, and unchecked is never a pass ------
    def guard_rev(self, fixture, h, *, deny=(), interim=False, budget=None, keys=""):
        request = self.factory.get("/", {k: v for k, v in (("keys", keys), ("h", h)) if v})
        request.user = ADMIN_USER
        request.bdh_fixture, request.bdh_now, request.bdh_deny_history = fixture, NOW, frozenset(deny)
        request.bdh_interim = interim
        with mock.patch.object(hubdata, "FIXTURE_BUDGET", budget or hubdata.HistoryBudget()):
            return json.loads(views.rev(request).content)["access"]

    def test_history_access_comes_from_the_view_and_spends_no_budget(self):
        keys = [f"hp-{i}" for i in range(1, 9)]
        spent = mock.Mock(side_effect=AssertionError("an access check spent a history token"))
        budget = mock.Mock(take=spent)
        acc = self.guard_rev("many_cards", ",".join(keys), deny=["hp-8"], budget=budget)
        self.assertEqual({k: acc[k]["history"] for k in keys}, {k: k != "hp-8" for k in keys},
                         "every key answered from the one view, the last as surely as the first")
        spent.assert_not_called()

    def test_interim_probe_is_round_robin_and_unchecked_is_null_never_true(self):
        """SDK 0.66 (no flag): the probe spends the budget in the page's order and stops when it's gone. The
        keys it didn't reach are None, and a revoked key late in the list is refused once the page asks for
        it first (oldest-verified first), however much the earlier keys keep using."""
        clock = FakeClock()
        budget = hubdata.HistoryBudget(clock=clock, sleep=clock.sleep)
        keys = [f"hp-{i}" for i in range(1, 9)]
        first = self.guard_rev("many_cards", ",".join(keys), deny=["hp-7"], interim=True, budget=budget)
        self.assertEqual([first[k]["history"] for k in keys], [True] * 5 + [None] * 3)
        clock.sleep(5)
        again = self.guard_rev("many_cards", ",".join(keys[5:] + keys[:5]), deny=["hp-7"], interim=True, budget=budget)
        self.assertEqual([again[k]["history"] for k in keys[5:]], [True, False, True])
        self.assertTrue(all(again[k]["history"] in (True, None) for k in keys[:5]))

    def test_keys_past_the_limit_are_unverified_not_skipped(self):
        many = [f"x{i}" for i in range(views.MAX_GUARD_KEYS + 3)] + ["hp-1"]
        acc = self.guard_rev("many_cards", ",".join(many), keys=",".join(many))
        self.assertIsNone(acc["hp-1"]["read"])
        self.assertIsNone(acc["hp-1"]["history"])
        self.assertEqual(len(acc), len(many), "every key the page registered gets an answer")

    def test_hub_down_note_is_the_same_on_the_server_and_live(self):
        """The note the server draws and the one the guard adds when the hub goes away later (and keeps beside
        data the deadline cleared) say the same thing, in the same element."""
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        words = re.search(r'var HUBDOWN = "([^"]+)"', js).group(1)
        for fixture, view, args in (("hub_unreachable", views.index, ()), ("hub_unreachable", views.detail, ("rheem-wh",))):
            body = self.page(view, fixture, ADMIN, *args)
            note = re.search(r'<div class="ha-note ha-note-warn ha-hubdown"[^>]*>.*?</div>', body)
            self.assertIsNotNone(note, f"{view.__name__}: no hub-down note")
            self.assertEqual(visible_text(note.group(0)).strip(), words)
        clear = js[js.index("function clearMain("):js.index("function clearDerived(")]
        self.assertIn('$(".ha-hubdown", main) ? hubDownNote()', clear, "clearing the page keeps the hub-down note")
        self.assertEqual(re.search(r'var SPARK_CANT = "([^"]+)"', js).group(1), "24 h trend · Couldn't load just now")

    def test_page_js_counts_only_true_as_verified_and_clears_at_the_deadline(self):
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        apply_ = js[js.index("function guardApply(j)"):js.index("window.haGuard")]
        self.assertIn("acc[k].read === true) ok(KINDS.read, k)", apply_)
        self.assertIn("acc[k].history === true) ok(KINDS.history, k)", apply_)
        self.assertEqual(apply_.count("stamp("), 1, "nothing but ok() (an explicit yes) stamps a registration")
        # Round 4: the deadline runs on its own clock, and a poll can't hang past the next one.
        poll = js[js.index("function poll()"):js.index("function schedule()")]
        self.assertNotIn("sweep()", poll, "the sweep must not wait on a poll")
        self.assertIn("setInterval(function () { if (denied) clearInterval(sweepTimer); else sweep(); }, 1000)", js)
        gp = js[js.index("function guardPoll()"):js.index("function poll()")]
        self.assertIn("signal: ctl ? ctl.signal", gp)
        lim = {k: int(v) for k, v in re.findall(r"(POLL_MS|POLL_TIMEOUT_MS) = (\d+)", js)}
        self.assertLess(lim["POLL_TIMEOUT_MS"], lim["POLL_MS"], "a poll gives up before the next is due")
        self.assertIn('oldestFirst(KINDS.history.p', js[js.index("function guardQuery()"):js.index("function unverified(")])

    def test_every_registration_kind_goes_through_the_one_expiry_path(self):
        """Every data-guard-<kind> a template or the page registers is in KINDS, has an expire(), and the sweep,
        the first stamps and unverified() walk KINDS rather than naming kinds, so a new kind can't be missed."""
        here = pathlib.Path(views.__file__).parent
        js = (here / "static/home_appliances/app.js").read_text()
        sources = js + "".join(t.read_text() for t in (here / "templates").rglob("*.html"))
        used = set(re.findall(r"data-guard-([a-z]+)", sources)) - {"deadline", "derived"}
        kinds_src = js[js.index("var KINDS = {"):js.index("function eachKind(")]
        declared = dict(re.findall(r'(\w+): \{ attr: "data-guard-([a-z]+)"', kinds_src))
        self.assertEqual(set(declared.values()), used, "a registration kind isn't in KINDS (or KINDS has a dead one)")
        self.assertEqual(kinds_src.count("expire: function"), len(declared), "every kind has its expire()")
        self.assertGreaterEqual(len(declared), 3)
        sweep = js[js.index("function sweep()"):js.index("function guardApply(")]
        self.assertIn("eachKind(", sweep)
        self.assertNotRegex(sweep, r'"[rha]:"|data-guard-(read|history|admin)', "the sweep names no kind of its own")
        unv = js[js.index("function unverified("):js.index("function sweep()")]
        self.assertIn("K.expire(key)", unv)
        stamps = js[js.index("function eachKind("):js.index("function guardQuery()")]
        self.assertIn("eachKind(", stamps, "every kind gets its first stamp at load")
        # What's drawn from several registrations goes with any of them.
        for k in ("read", "admin"):
            body = kinds_src[kinds_src.index(f"{k}: {{ attr"):]
            self.assertIn("clearDerived()", body[:body.index("} }")])
        self.assertIn("clearDerived()", js[js.index("function dropRead("):js.index("function dropHistory(")])

    def test_admin_content_is_registered(self):
        for fixture in ("hub_incident", "sp_like"):
            body = self.page(views.index, fixture, ADMIN)
            main = re.search(r"<main[^>]*>", body).group(0)
            self.assertIn('data-guard-admin="admin"', main)
        body = self.page(views.index, "hub_incident", ADMIN)
        self.assertIn("ha-hubinc", body, "the fixture shows a hub incident to expire")
        self.assertIn('class="ha-summary" aria-live="polite" data-guard-derived', body)

    def test_an_unreachable_hub_vouches_for_no_history(self):
        acc = self.guard_rev("hub_unreachable", "arctic-hp1,rheem-wh", keys="arctic-hp1")
        self.assertIs(acc["arctic-hp1"]["read"], True, "reads come from the cached view")
        self.assertIsNone(acc["arctic-hp1"]["history"])
        self.assertIsNone(acc["rheem-wh"]["history"])

    def test_an_unreachable_reply_renews_no_registration_kind(self):
        """Round 5: a cached answer keeps its rev (and its old flags) on purpose, so "rev is set" isn't "the hub
        answered". The one renewal path (ok()) refuses any reply that isn't fresh, for every kind there is."""
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        fresh = re.search(r"function fresh\(j\) \{ return ([^;]+); \}", js)
        self.assertIsNotNone(fresh, "no fresh() predicate")
        for part in ("j.rev !== null", "j.rev !== undefined", "!j.unreachable"):
            self.assertIn(part, fresh.group(1))
        apply_ = js[js.index("function guardApply(j)"):js.index("window.haGuard")]
        self.assertIn("live = fresh(j)", apply_)
        self.assertRegex(apply_, r"function ok\(K, k\) \{ if \(!live\) return; stamp\(")
        # Every stamp is the definition, the page-load stamp, or inside ok(): nothing renews around the check.
        stamps = [m.start() for m in re.finditer(r"\bstamp\(", js)]
        ok_at = js.index("function ok(K, k)")
        load = js.index("registered(K.attr).forEach(function (k) { stamp(K.p, k, t); })")
        allowed = {js.index("function stamp(") + len("function "), load + js[load:].index("stamp("),
                   ok_at + js[ok_at:].index("stamp(")}
        self.assertEqual(set(stamps), allowed, "a stamp outside ok() could renew a kind on a cached reply")
        kinds = re.findall(r"^    (\w+): \{ attr: ", js[js.index("var KINDS = {"):js.index("function eachKind(")], re.M)
        self.assertEqual(sorted(kinds), ["admin", "history", "read"])
        for kind in kinds:
            self.assertIn(f"ok(KINDS.{kind}, k)", apply_, f"{kind} isn't renewed through ok()")
        # The server does mark a cached answer, and keeps a rev (which is why the rev alone can't vouch).
        request = self.factory.get("/", {"keys": "arctic-hp1"})
        request.user = ADMIN_USER
        request.bdh_fixture, request.bdh_now, request.bdh_deny_history, request.bdh_interim = (
            "hub_unreachable", NOW, frozenset(), False)
        body = json.loads(views.rev(request).content)
        self.assertIs(body["unreachable"], True)
        self.assertIsNotNone(body["rev"])

    def test_every_cleared_page_but_the_overview_keeps_its_way_back(self):
        """ux r8 + lead: past the deadline the wall had no way back from a cleared page; reviewer r7: keeping the page's
        own link ("‹ Heat pump 1", /a/<key>) leaked the name and key once read access could no longer be vouched for.
        clearMain draws the generic "‹ All appliances" to the overview on every page that has a back link; the
        overview has none. Every page kind is listed here, so a new page without a back link fails."""
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        clear = js[js.index("function clearMain("):js.index("function clearDerived(")]
        self.assertNotIn("outerHTML", clear, "clearMain must not copy page markup (it can carry the name or key)")
        self.assertIn('main.getAttribute("data-index-url")', clear)
        self.assertIn("BACK_HOME", clear)
        self.assertIn("main.innerHTML = back + down + ", clear)
        back_home = re.search(r'var BACK_HOME = "([^"]+)"', js).group(1)
        self.assertEqual(back_home, "‹ All appliances")
        index_url = reverse("home_appliances_index")
        pages = {"index": (views.index, ()), "detail": (views.detail, ("arctic-hp1",)),
                 "changes": (views.changes, ("arctic-hp1",)), "details": (views.details, ("arctic-hp1",))}
        html_views = {p.name for p in __import__("home_appliances.urls", fromlist=["urlpatterns"]).urlpatterns
                      if p.callback.__name__ in ("index", "detail", "changes", "details", "chart", "rev", "action")}
        self.assertEqual({n.replace("home_appliances_", "") for n in html_views} - {"chart", "rev", "action"}, set(pages),
                         "a page kind isn't covered here")
        for name, (view, args) in pages.items():
            with self.subTest(page=name):
                body = self.page(view, "hub_unreachable", ADMIN, *args)
                links = re.findall(r'<a class="ha-back" href="[^"]*">[^<]*</a>', body)
                self.assertEqual(len(links), 0 if name == "index" else 1)
                # What clearMain will draw: the generic link from data-index-url, which names no appliance.
                main = re.search(r"<main [^>]*>", body).group(0)
                url = re.search(r'data-index-url="([^"]*)"', main).group(1)
                self.assertEqual(url, index_url)
                for leak in ("arctic-hp1", "Heat pump 1"):
                    self.assertNotIn(leak, url + back_home)
    def test_no_changes_is_said_only_when_a_reachable_hub_had_none(self):
        """ux r7: "No changes from the hub yet." on a page the hub couldn't be asked for was a false claim."""
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        self.assertEqual(re.search(r'var NO_CHANGES = "([^"]+)"', js).group(1), views.NO_CHANGES)
        self.assertEqual(re.search(r'var CANT = "([^"]+)"', js).group(1), views.CANT_LOAD)
        down = [self.page(views.detail, "hub_unreachable", ADMIN, "arctic-hp1"),
                self.page(views.detail, "hub_unreachable", ADMIN, "arctic-hp1", tab="changes"),
                self.page(views.changes, "hub_unreachable", ADMIN, "arctic-hp1")]
        for body in down:
            self.assertNotIn(views.NO_CHANGES, body)
            self.assertIn(f"<p class=\"ha-muted\" data-ha-nochanges>{views.CANT_LOAD}</p>", body.replace("&#x27;", "'"))
        up = self.page(views.detail, "sp_like", ADMIN, "arctic-hp1")
        self.assertIn(f"data-ha-nochanges>{views.NO_CHANGES}</p>", up)

    def test_page_js_drops_data_on_denial_and_never_defers_it(self):
        """The browser behaviour is proven by tools/shots/browser_checks.py on builder; this pins the contract
        the page relies on, so a refactor can't quietly move a denial behind the "busy" deferral."""
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        guard = js[js.index("function guardPoll()"):js.index("function poll()")]
        poll = js[js.index("function poll()"):js.index("function schedule()")]
        self.assertIn("guardApply(j)", guard, "every poll answer goes through the guard first")
        self.assertLess(poll.index("guardPoll()"), poll.index("if (staged || sheetOpen"))
        apply = js[js.index("function guardApply(j)"):js.index("function guardPoll()")]
        for check in ("denyAll(true)", "read === false", "dropHistory(k)"):
            self.assertIn(check, apply)
        self.assertNotIn("historyShown", guard + apply, "registered history is checked on screen or not")
        self.assertRegex(js, r"function refused\(r\)[\s\S]*?401[\s\S]*?403[\s\S]*?404[\s\S]*?redirected")
        self.assertRegex(js, r'data-ha-tab"\) === "history"\) guardPoll\(\)\.then',
                         "showing History again checks access before the cached ask is reused")
        self.assertIn('lastAsk = ""', js[js.index("function dropHistory("):js.index("function guardApply(")])
        self.assertIn('getAttribute("data-stops")', js, "the stepper walks the server's stops")
        self.assertNotIn("function fmt(", js, "one set-point formatter, on the server")

    # -- review round 2: one guard for every page with protected data -------------------------------------
    #: Every URL of the app: an HTML page with a recipe below, or a JSON endpoint. A new URL fails
    #: test_every_page_registers_with_the_guard until it is classified (and, if it is a page, guarded).
    JSON_URLS = {"home_appliances_chart", "home_appliances_rev", "home_appliances_action"}
    PAGE_URLS = {"home_appliances_index": (views.index, False), "home_appliances_detail": (views.detail, True),
                 "home_appliances_changes": (views.changes, True), "home_appliances_details": (views.details, True)}
    #: Page templates (the ones that extend base.html) and the page that renders each.
    PAGE_TEMPLATES = {"overview.html", "detail.html", "changes.html", "details.html"}
    #: Markup that shows protected data, and the guard attribute its tag must carry.
    PROTECTED = (("ha-spark", "data-guard-history"), ("ha-history", "data-guard-history"),
                 ("ha-card", "data-guard-read"))

    def _fixtures(self):
        return sorted(f.stem for f in (pathlib.Path(__file__).parent / "fixtures" / "view").glob("*.json"))

    def test_every_page_registers_with_the_guard(self):
        from home_appliances import urls

        names = {u.name for u in urls.urlpatterns}
        self.assertEqual(names, set(self.PAGE_URLS) | self.JSON_URLS, "classify every new URL here")
        tdir = pathlib.Path(views.__file__).parent / "templates" / "home_appliances"
        pages = {t.name for t in tdir.glob("*.html") if '{% extends "base.html" %}' in t.read_text(encoding="utf-8")}
        self.assertEqual(pages, self.PAGE_TEMPLATES, "a new page template must be rendered and checked below")
        seen = set()
        for fixture in self._fixtures():
            for role in (ADMIN, GUEST):
                for name, (view, per_key) in self.PAGE_URLS.items():
                    for key in (self.keys(fixture, role) if per_key else [None])[:3]:
                        try:
                            resp = self.call(view, fixture, role, *([key] if key else []))
                        except Http404:
                            continue  # not this visitor's page (admins only): nothing rendered to guard
                        if resp.status_code != 200:
                            continue
                        body = resp.content.decode()
                        where = f"{name} {fixture} {role} {key}"
                        main = re.search(r"<main\b[^>]*>", body).group(0)
                        self.assertIn("data-rev-url=", main, where)
                        self.assertIn("home_appliances/app.js", body, f"{where}: no guard script")
                        if role == ADMIN:
                            self.assertIn("data-guard-admin", main, f"{where}: admin data not registered")
                        if key:
                            self.assertIn(f'data-guard-read="{key}"', main, where)
                        for cls, attr in self.PROTECTED:
                            for tag in re.findall(r'<[a-z]+\b[^>]*\bclass="(?:[^"]* )?%s(?: [^"]*)?"[^>]*>' % cls, body):
                                self.assertRegex(tag, attr + r'="[^"]+"', f"{where}: {cls} not registered: {tag}")
                                seen.add(cls)
                        if "ha-chartbox" in body:
                            self.assertRegex(body, r'class="ha-panel ha-history"[^>]*data-guard-history=')
        self.assertEqual(seen, {c for c, _ in self.PROTECTED}, "every kind of protected markup was exercised")

    def test_refused_history_reads_the_same_rendered_and_live(self):
        """ux §3.15: guest and admin words, the admin link, and the live denial (app.js clones #ha-nohistory)
        showing exactly what the server renders."""
        line = re.compile(r'<p class="ha-muted ha-noaccess-line"[^>]*>.*?</p>', re.S)
        for fixture, role, key, text in (
                ("sp_like", ADMIN, "arctic-hp1", "This app can't read history. Allow it in Settings → Apps → Appliances ›"),
                ("guest_shared", GUEST, "arctic-hp1", "History isn't available here.")):
            with self.subTest(role=role):
                denied = self.denied(views.detail, fixture, role, key, deny=[key]).content.decode()
                live = self.page(views.detail, fixture, role, key)
                tpl = re.search(r'<template id="ha-nohistory">(.*?)</template>', live, re.S).group(1)
                served = line.findall(denied)
                self.assertEqual(len(served), 2, "the line, and the same line in the template")
                self.assertEqual(served[0].strip(), line.search(tpl).group(0).strip())
                self.assertEqual(visible_text(served[0]).strip(), text)
                if role == ADMIN:
                    self.assertIn('data-bdh-nav="hub_settings_app"', served[0])
                    self.assertIn('data-bdh-args="[&quot;home_appliances&quot;]"', served[0])
                else:
                    self.assertNotIn("data-bdh-nav", served[0])
        js = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.js").read_text()
        deny = js[js.index("function denyHistory("):js.index("function denyAll(")]
        self.assertIn('getElementById("ha-nohistory")', deny)
        self.assertNotRegex(deny, r"textContent\s*=", "no second copy of the words in the script")
        css = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.css").read_text()
        rule = re.search(r"\.ha-noaccess-line \{([^}]*)\}", css).group(1)
        self.assertNotRegex(rule, r"font-size|color", "same size and colour as the empty line (.ha-muted)")
        empty = (pathlib.Path(views.__file__).parent / "templates/home_appliances/detail.html").read_text()
        self.assertIn('<p class="ha-muted" data-ha-nochanges>{{ no_changes }}</p>', empty, "the line it must match")

    def test_every_stepper_tap_changes_what_is_shown(self):
        """The stepper's stops read differently from each other, in order, over the whole grid, in °C and °F,
        and the value on screen before a tap is the stop's own text (51.5 °C is "51.5°C", never "52°C")."""
        from bdh_sdk import units as hub_units

        for system in ("metric", "imperial"):
            u = hub_units.units(system)
            with self.subTest(units=system):
                stops = present.setpoint_stops(43.5, 60, 0.5, u)
                texts = [t for _c, t in stops]
                self.assertEqual(len(texts), len(set(texts)), texts)
                nums = [float(t.rstrip("°CF")) for t in texts]
                self.assertEqual(nums, sorted(nums))
                self.assertEqual((stops[0][0], stops[-1][0]), (43.5, 60))
                for c, t in stops:
                    self.assertEqual(present.value_text("water_heater/1", "setpoint", c, u), t)
        imperial = hub_units.units("imperial")
        self.assertEqual([t for _c, t in present.setpoint_stops(43.5, 60, 0.5, imperial)].count("118°F"), 1)
        self.assertEqual(present.value_text("water_heater/1", "setpoint", 51.5, hub_units.units("metric")), "51.5°C")
        body = self.page(views.detail, "maintenance_due", ADMIN, "rheem-wh")
        stepper = body.split('class="ha-stepper"')[1].split("</div>")[0]
        self.assertIn('data-value="51.5"', stepper)
        self.assertIn(">51.5°C<", stepper)
        self.assertIn("51.5°C", visible_text(body.split('class="ha-stepper"')[0]), "the Set to fact agrees")

    def test_detail_spends_no_history_budget(self):
        """Charts are drawn once, by api/chart at the real width; the page itself asks the hub for no history."""
        class Hub(hubdata.FixtureHub):
            calls = 0

            def series(self, *a):
                Hub.calls += 1
                return super().series(*a)
        hub = Hub("sp_like", now=NOW)
        request = self.factory.get("/")
        request.user = ADMIN_USER
        from unittest import mock
        with mock.patch.object(hubdata, "for_request", return_value=hub):
            views.detail(request, "arctic-hp1")
        self.assertEqual(Hub.calls, 0)


    # -- UX round 1 (d405aa6): one test per class -----------------------------------------------------------
    def test_routine_maintenance_is_said_but_keeps_the_pill_good(self):
        for name in ("maintenance_due", "sp_like"):
            with self.subTest(fixture=name):
                ov = present.overview(hubdata.FixtureHub(name, now=NOW).view(ADMIN), ADMIN)
                c = next(c for c in ov["cards"] if c["key"] == "rheem-wh")
                self.assertEqual(c["verdict"], "good")
                self.assertEqual(c["pill"]["word"], "Good")
                self.assertEqual(c["headline"], "Routine maintenance: clean the air filter.")

    def test_unreachable_with_cached_values_says_how_old_and_disables_controls(self):
        body = self.page(views.index, "hub_unreachable")
        self.assertIn("Last reading 10:25 AM", visible_text(body))
        self.assertIn('class="ha-asof-ic"', body)
        self.assertNotIn("As of ", visible_text(body), "cached values never look live")
        detail = self.page(views.detail, "hub_unreachable", ADMIN, "rheem-wh")
        self.assertIn("Can't change it right now: can't reach the hub.", visible_text(detail))
        ctl = detail.split('aria-label="Controls"')[1].split("</section>")[0]
        for tag in re.findall(r"<button\b[^>]*>", ctl):
            if "data-ha-send" in tag or "data-ha-cancel" in tag or "data-ha-wait" in tag or "data-ha-force-send" in tag:
                continue
            self.assertIn("disabled", tag, tag)
        self.assertNotIn("Send anyway", visible_text(ctl))

    def test_no_card_action_while_controls_cannot_be_used(self):
        """ux r2 finding 1: the Deck lights card offered "Turn off" while the hub was unreachable. A card's
        action uses the Controls section's own predicate, so no state can show one and disable the other."""
        live = self.page(views.index, "sp_like", ADMIN)
        self.assertIn("Turn off", visible_text(live), "the fixture's lights are on and usable")
        for role in (ADMIN, GUEST):
            with self.subTest(role=role):
                body = self.page(views.index, "hub_unreachable", role)
                self.assertNotIn("Turn off", visible_text(body))
                self.assertNotIn("Turn on", visible_text(body))
                self.assertNotIn('data-control="power"', body)
        view = hubdata.FixtureHub("sp_like", now=NOW).view(ADMIN)
        for a in view["appliances"]:
            for unreachable in (False, True):
                v = dict(view, unreachable=unreachable)
                c = present.card(a, v, hub_units.units(view.get("units")), present.tzinfo(view), ADMIN)
                if c["action"]:
                    self.assertEqual(present.control_state(a, unreachable), "ok", (a["key"], unreachable))

    def test_hub_down_with_nothing_cached_is_one_centred_state(self):
        for view, args in ((views.index, ()), (views.detail, ("arctic-hp1",))):
            for role in (ADMIN, GUEST):
                with self.subTest(view=view.__name__, role=role):
                    body = self.page(view, "hub_down", role, *args)
                    text = visible_text(body)
                    self.assertIn('class="ha-down"', body)
                    self.assertIn("data-ha-retry", body)
                    self.assertIn('data-down="1"', body)
                    for w in ("Can't reach the hub right now.", "This page keeps trying by itself.", "Try now"):
                        self.assertIn(w, text)
                    self.assertNotIn("Trying again.", text, "one message, not a banner over an empty page")
                    self.assertNotIn("ha-card", body)

    def test_urgent_worst_verdict_says_attention_now(self):
        """The title follows the worst verdict: Urgent says "needs attention now"; nothing else does."""
        ov = present.overview(hubdata.FixtureHub("urgent_unshared", now=NOW).view(ADMIN), ADMIN)
        self.assertEqual(ov["summary"]["big"], "Water heater needs attention now")
        cards = [{"name": "Water heater", "verdict": "critical", "headline": "", "stale": False},
                 {"name": "Heat pump 2", "verdict": "check", "headline": "", "stale": False},
                 {"name": "Deck lights", "verdict": "good", "headline": "", "stale": False}]
        self.assertEqual(present.summary(cards, ADMIN)["big"], "2 appliances need attention now")
        for name in hubdata.fixture_names():
            for role in (ADMIN, GUEST):
                try:
                    view = hubdata.FixtureHub(name, now=NOW).view(role)
                except hubdata.HubUnavailable:
                    continue
                ov = present.overview(view, role)
                if not ov["summary"] or not ov["cards"]:
                    continue
                worst = ov["cards"][0]["verdict"]
                with self.subTest(fixture=name, role=role):
                    if worst == "critical":
                        self.assertRegex(ov["summary"]["big"], r"needs? attention now$")
                    else:
                        self.assertNotIn("attention now", ov["summary"]["big"])

    def test_guest_banner_names_without_verdict_words(self):
        s = present.overview(hubdata.FixtureHub("sp_like", now=NOW).view(GUEST), GUEST)["summary"]
        self.assertEqual(s["sub"], "Cat feeder and Heat pump 2. Everything else is working normally.")
        one = present.summary([{"name": "Deck lights", "verdict": "good", "headline": "", "stale": False}], GUEST)
        self.assertEqual(one["big"], "Everything is working normally")
        self.assertEqual(one["sub"], "", "no second line repeating the title")
        self.assertNotIn("It's working normally", visible_text(self.page(views.index, "vendor_link", GUEST)))

    def test_hard_cap_is_one_line_and_hides_send_anyway(self):
        body = self.page(views.detail, "cap_reached", ADMIN, "rheem-wh")
        mode = body.split('data-control="mode"')[1].split('data-control="setpoint"')[0]
        text = visible_text(mode)
        self.assertIn("Limit reached · next mode change at 1:27 PM", text)
        self.assertNotIn("0 of 4", text)
        self.assertNotIn("Send anyway", text)
        self.assertNotIn("data-ha-forcebox", mode)

    def test_send_anyway_confirm_sits_with_its_own_control(self):
        body = self.page(views.detail, "sp_like", ADMIN, "rheem-wh")
        for name, label in (("mode", "Mode"), ("setpoint", "Temperature")):
            with self.subTest(control=name):
                row = body.split(f'class="ha-ctl" data-control="{name}"')[1].split('class="ha-ctl"')[0]
                self.assertIn(f'data-ha-force="{name}"', row)
                box = row.split(f'data-ha-forcebox="{name}"')[1]
                self.assertIn("ha-pop-scrim", box, "the phone sheet has a dimmed backdrop")
                self.assertIn(f"<b>{label}:</b>", box)
        self.assertEqual(body.count("data-ha-forcebox="), 2, "one confirm per control, none at the panel's end")

    def test_type_facts_never_repeat_the_big_reading(self):
        hub = hubdata.FixtureHub("sp_like", now=NOW)
        view = hub.view(ADMIN)
        u = hub_units.units(view["units"])
        feeder = [f["label"] for f in present.now_facts(present.find(view, "petkit-cat"), u, TZ)]
        self.assertEqual(feeder, ["Food"])
        self.assertEqual(present.now_facts(present.find(view, "govee-deck"), u, TZ), [])
        text = visible_text(self.page(views.detail, "sp_like", ADMIN, "petkit-cat"))
        self.assertNotIn("Open PetKit", text)
        self.assertIn("Feeding, schedules and portions are in PetKit ›", text)

    def test_hidden_children_link_to_hub_alerts(self):
        body = self.page(views.detail, "incident_family_hidden_child", ADMIN, "arctic-hp2")
        line = body.split('class="ha-hidden-line"')[1].split("</div>")[0]
        self.assertIn('data-bdh-nav="hub_alerts"', line)
        self.assertIn("Since 8:57 AM", visible_text(line))
        css = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.css").read_text()
        self.assertIn('class="ha-dot"', line, "the separator can be dropped when the line stacks")
        self.assertRegex(css, r"max-width: 600px\) \{[^@]*\.ha-hidden-line \.ha-dot \{ display: none")

    def test_every_nav_target_is_one_the_hub_resolves(self):
        """``data-bdh-nav`` names resolve through the hub's navigation list (plan §3.3, M8a-1): a new name
        needs the hub side too, so it must be added here on purpose."""
        # hub_settings_app (one app's Manage page, args [app_id]) is already in the hub's NAV_NAMES on main.
        known = {"hub_settings_connectors", "hub_settings_apps", "hub_settings_app", "hub_app", "appliances_manual",
                 "hub_alerts"}
        seen = set()
        for name in hubdata.fixture_names():
            for role in (ADMIN, GUEST):
                pages = [self.page(views.index, name, role)]
                for key in self.keys(name, role):
                    pages.append(self.page(views.detail, name, role, key))
                for body in pages:
                    seen |= set(re.findall(r'data-bdh-nav="([^"]+)"', body))
        self.assertLessEqual(seen, known)
        self.assertIn("hub_alerts", seen)

    def test_empty_chart_collapses_to_one_line(self):
        day = json.loads(self.call(views.chart, "sp_like", ADMIN, "arctic-hp2", range="24h", w="900").content)
        cop = next(c for c in day["charts"] if c["id"] == "cop")
        self.assertEqual((cop["empty"], cop["retry"], cop["note"], cop["svg"]),
                         (True, False, "No data in the last 24 hours", ""))
        css = (pathlib.Path(views.__file__).parent / "static/home_appliances/app.css").read_text()
        self.assertRegex(css, r"\.ha-cnote \{[^}]*white-space: pre", "a flex title drops the space before the dot")
        out = json.loads(self.call(views.chart, "sp_like", ADMIN, "arctic-hp2", range="7d", w="900").content)
        cop = next(c for c in out["charts"] if c["id"] == "cop")
        self.assertEqual((cop["empty"], cop["note"], cop["svg"]), (True, "No data in the last 7 days", ""))


class Charts(SimpleTestCase):
    def hub(self, points):
        class Hub:
            def series(self, key, sensor, since, until, step):
                return points(since, until, step)

            def segments(self, *a):
                return []

            def feeds(self, *a):
                return []
        return Hub()

    def render(self, points, width=820, phone=False):
        a = {"key": "k", "type": "heat_pump/1", "values": {"outdoor_temp": {"value": 1, "at": NOW}}, "history": {}}
        view = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [a]}
        return charts.render(self.hub(points), a, view, "outdoor", "24h", width, phone)

    def test_empty_one_and_many_points(self):
        empty = self.render(lambda s, u, st: [])
        self.assertTrue(empty["empty"])
        self.assertEqual(empty["svg"], "")
        self.assertEqual(empty["note"], "No data in the last 24 hours")
        all_gap = self.render(lambda s, u, st: [[s.timestamp() + i * 600, None] for i in range(100)])
        self.assertTrue(all_gap["empty"], "a series that is all gaps is no line")
        one = self.render(lambda s, u, st: [[u.timestamp() - 60, 3.0]])
        self.assertTrue(one["svg"].startswith("<svg"))
        many = self.render(lambda s, u, st: [[s.timestamp() + i * 17, (i % 50) / 5.0] for i in range(5000)])
        self.assertLessEqual(len(many["points"]), 600)
        self.assertLess(len(many["svg"]), 120_000)

    def test_gaps_are_not_bridged(self):
        def pts(s, u, st):
            out = []
            t = s.timestamp()
            while t < u.timestamp():
                out.append([t, None if s.timestamp() + 3600 * 5 < t < s.timestamp() + 3600 * 8 else 4.0])
                t += st
            return out
        svg = self.render(pts)["svg"]
        self.assertIn("No data", svg)
        path = re.search(r'<path class="l1" d="([^"]+)"', svg).group(1)
        self.assertEqual(path.count("M"), 2, "a gap starts a new subpath")

    def test_phone_and_narrow_widths(self):
        for w in (320, 390, 601, 900, 1920):
            with self.subTest(width=w):
                out = self.render(lambda s, u, st: [[s.timestamp() + i * st, i % 7] for i in range(288)], w, w <= 600)
                self.assertIn(f'viewBox="0 0 {w} ', out["svg"])

    def render_chart(self, chart_id, points, width, phone):
        a = {"key": "k", "type": "heat_pump/1", "values": reported("heat_pump/1"), "history": {}}
        view = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [a]}
        return charts.render(self.hub(points), a, view, chart_id, "30d", width, phone)

    def test_lines_of_one_kind_share_a_unit(self):
        """Idle power (85 W) next to heat out (6.9 kW) must be one kW axis, not W and kW."""
        class Hub:
            def series(self, key, sensor, since, until, step):
                v = 85 if sensor == "power_w" else 6900
                return [[since.timestamp() + i * step, v + i % 5] for i in range(100)]

            def segments(self, *a):
                return []

            def feeds(self, *a):
                return []
        a = {"key": "k", "type": "heat_pump/1", "values": reported("heat_pump/1"), "history": {}}
        view = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [a]}
        svg = charts.render(Hub(), a, view, "power", "24h", 900, False)["svg"]
        self.assertNotIn('class="ax2"', svg)
        self.assertIn("Power 0.1 kW", visible_text(svg))

    def test_axis_never_crosses_zero_for_one_signed_data(self):
        """An idle pump (heat out 0 W) must not get a "−50 W" tick: padding stops at zero."""
        for vals in ([0.0, 0.0, 85.0], [0.0] * 5, [3.0, 7.0], [-6.0, -2.0], [-3.0, 0.0]):
            lo, hi = charts._scales([{"unit": " W", "v": vals}])[0][:2]
            if min(vals) >= 0:
                self.assertGreaterEqual(lo, 0, vals)
            if max(vals) <= 0 and min(vals) < 0:
                self.assertLessEqual(hi, 0, vals)
            self.assertLessEqual(lo, min(vals)); self.assertGreaterEqual(hi, max(vals))

    def test_each_unit_has_its_own_axis(self):
        """The tank temperature was drawn against the hot-water % axis (126°F sat at "60%")."""
        values = {"hot_water_pct": 70, "upper_tank_temp": 52, "outlet_temp": 42, "inlet_temp": 38, "outdoor_temp": -6,
                  "power_w": 2100, "heat_out_w": 6900, "cop": 3.2, "brightness_pct": 60}

        class Hub:
            def series(self, key, sensor, since, until, step):
                return [[since.timestamp() + i * step, values.get(sensor, 1) + i % 5] for i in range(200)]

            def segments(self, *a):
                return []

            def feeds(self, *a):
                return []
        for contract, specs in charts.CHARTS.items():
            for chart_spec in specs:
                if chart_spec.get("kind") == "feeds":
                    continue
                for phone, width in ((False, 900), (True, 390)):
                    a = {"key": "k", "type": contract, "values": reported(contract), "history": {}}
                    view = {"now": NOW, "tz": "America/Vancouver", "units": "imperial", "appliances": [a]}
                    with self.subTest(contract=contract, chart=chart_spec["id"], phone=phone):
                        svg = charts.render(Hub(), a, view, chart_spec["id"], "24h", width, phone)["svg"]
                        left = re.findall(r'<text class="ax" [^>]*text-anchor="end"[^>]*>([^<]+)<', svg)
                        right = re.findall(r'<text class="ax2" x="([\d.]+)"[^>]*>([^<]+)<', svg)
                        sensors = [s[0][0] for s in chart_spec["lines"]]
                        units = {charts._convert(s, [1.0], hub_units.units("imperial"))[1] for s in sensors}
                        if len(units) == 2:
                            self.assertTrue(right, "a second unit needs its own axis")
                            self.assertNotEqual({l[-1] for l in left}, {r[1][-1] for r in right})
                            x1 = float(re.search(r'data-x1="([\d.]+)"', svg).group(1))
                            for x, label in right:
                                self.assertLessEqual(float(x) + len(label) * 14 * 0.55, width, label)
                                self.assertGreater(float(x), x1)
                            for m in re.finditer(r'<text class="lab\d" x="([\d.]+)"[^>]*>([^<]+)<', svg):
                                if not phone:
                                    self.assertGreater(float(m.group(1)), max(float(x) for x, _l in right),
                                                       "end labels sit right of the second axis")
                        else:
                            self.assertFalse(right, "one unit, one axis")

    def test_tick_labels_fit_left_of_the_axis(self):
        """30-day power reached 15 kW and the tick label "15.0 kW" was clipped at the left edge."""
        out = self.render_chart("power", lambda s, u, st: [[s.timestamp() + i * st, 2000 + (i % 9) * 1500] for i in range(300)], 900, False)
        x0 = float(re.search(r'data-x0="([\d.]+)"', out["svg"]).group(1))
        for label in re.findall(r'<text class="ax" x="[\d.]+" y="[\d.]+" text-anchor="end"[^>]*>([^<]+)<', out["svg"]):
            self.assertGreaterEqual(x0 - 8, len(label) * 16 * 0.55, label)
            self.assertNotRegex(label, r"\.0 kW$", "a whole-number tick has no decimals")

    def test_narrow_charts_put_labels_above_the_plot(self):
        """On a phone the end labels sat on top of the lines; they belong in a legend above the plot."""
        for w in (300, 390, 560):
            with self.subTest(width=w):
                out = self.render_chart("water", lambda s, u, st: [[s.timestamp() + i * st, 30 + i % 11] for i in range(300)], w, True)
                top = min(float(y) for y in re.findall(r'<line class="gl" [^>]*y1="([\d.]+)"', out["svg"]))
                labs = re.findall(r'<text class="lab\d" x="([\d.]+)" y="([\d.]+)"[^>]*>([^<]+)<', out["svg"])
                self.assertEqual(len(labs), 2)
                for x, y, text in labs:
                    self.assertLess(float(y), top, text)
                    self.assertLessEqual(float(x) + len(text) * 15 * 0.56, w, text)

    def test_every_chart_line_sensor_has_a_label(self):
        for contract, specs in charts.CHARTS.items():
            for c in specs:
                for sensors, _lbl in c.get("lines", ()):
                    for s in sensors:
                        self.assertIn(s, labels.SENSOR_LABELS[contract], (contract, s))


    def test_stacked_charts_share_one_plot_width(self):
        """Times line up down the stack: every drawn chart of a page has the same left and right plot edge."""
        hub = hubdata.FixtureHub("sp_like", now=NOW)
        view = hub.view(ADMIN)
        a = present.find(view, "arctic-hp1")
        for width, phone in ((820, False), (1200, False), (601, False), (390, True)):
            for rng in ("24h", "30d"):
                with self.subTest(width=width, phone=phone, range=rng):
                    outs = [o for o in charts.render_all(hub, a, view, rng, width, phone) if not o["empty"]]
                    self.assertGreater(len(outs), 1)
                    edges = {(re.search(r'data-x0="([\d.]+)"', o["svg"]).group(1),
                              re.search(r'data-x1="([\d.]+)"', o["svg"]).group(1)) for o in outs}
                    self.assertEqual(len(edges), 1, edges)
                    for o in outs:  # the shared edges still leave room for every label
                        for x, text in re.findall(r'<text class="(?:lab\d|ax2)" x="([\d.]+)"[^>]*>([^<]+)<', o["svg"]):
                            self.assertLessEqual(float(x) + len(text) * 17 * 0.56, width + 1, text)

    def test_render_all_asks_the_hub_once_per_series(self):
        calls = []

        class Hub:
            def series(self, key, sensor, since, until, step):
                calls.append(sensor)
                return [[since.timestamp() + i * step, 3.0 + i % 4] for i in range(100)]

            def segments(self, *a):
                return []

            def feeds(self, *a):
                return []
        values = {s: {"value": 1.0, "at": NOW} for s in ("outlet_temp", "inlet_temp", "outdoor_temp", "power_w",
                                                          "heat_out_w", "cop")}
        a = {"key": "k", "type": "heat_pump/1", "values": values, "history": {}}
        view = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [a]}
        charts.render_all(Hub(), a, view, "24h", 820)
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(sorted(calls), sorted(values), "one call per reported sensor, none for fallbacks it lacks")

    def test_band_says_no_data_and_the_current_value_at_its_end(self):
        hub = hubdata.FixtureHub("sp_like", now=NOW)
        view = hub.view(ADMIN)
        a = present.find(view, "rheem-wh")
        for width, phone in ((820, False), (390, True)):
            with self.subTest(width=width):
                out = charts.render(hub, a, view, "tank", "24h", width, phone)
                svg = out["svg"]
                x1 = float(re.search(r'data-x1="([\d.]+)"', svg).group(1))
                # The last 40 minutes are too short for "Electric": it moves out of the band (ux §4), into the
                # end-label column on the wall and under the band at the plot's right edge on phone.
                if phone:
                    cur = re.search(r'<text class="bt bu" x="([\d.]+)"[^>]*text-anchor="end"[^>]*>([^<]+)<', svg)
                    self.assertAlmostEqual(float(cur.group(1)), x1, places=0)
                else:
                    cur = re.search(r'<text class="bt be" x="([\d.]+)"[^>]*text-anchor="start"[^>]*>([^<]+)<', svg)
                    self.assertGreater(float(cur.group(1)), x1)
                self.assertIsNotNone(cur, "the current mode is labelled")
                self.assertEqual(cur.group(2), "Electric")

        class Hub:
            def series(self, key, sensor, since, until, step):
                return [[since.timestamp() + i * step, 50.0] for i in range(100)]

            def segments(self, key, sensor, since, until):
                mid = since.timestamp() + (until - since).total_seconds() / 2
                return [[since.timestamp(), mid, None], [mid, until.timestamp(), "eco"]]

            def feeds(self, *a):
                return []
        b = {"key": "k", "type": "water_heater/1", "values": reported("water_heater/1"), "history": {}}
        v = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [b]}
        svg = charts.render(Hub(), b, v, "tank", "24h", 820)["svg"]
        self.assertIn('class="bt gp"', svg)
        self.assertIn(">No data<", svg.split('class="bgap"')[1])

    def test_tick_steps_are_round_and_even(self):
        """ux r2 finding 3: a 2.5 step drew "0, 2, 5, 8". Every step is 1, 2, 3 or 5 x 10^n (25 only from
        25 up), and every label is an exact multiple of it at the decimals the step needs."""
        import random

        rng = random.Random(54)
        for _ in range(4000):
            lo = rng.uniform(-60, 60) * 10 ** rng.randint(-2, 3)
            hi = lo + rng.uniform(0.01, 80) * 10 ** rng.randint(-2, 3)
            with self.subTest(lo=lo, hi=hi):
                lo2, hi2, ticks, step = charts._nice(lo, hi, 4)
                mant = step / 10 ** math.floor(math.log10(step))
                allowed = {1, 2, 2.5, 3, 5} if step >= 25 else ({1, 2, 3, 5} if step >= 1 else {1, 2, 5})
                self.assertIn(round(mant, 6), allowed, step)
                self.assertLessEqual(lo2, lo + 1e-9)
                self.assertGreaterEqual(hi2, hi - 1e-9)
                labels_ = [charts._fmt(t, "", step) for t in ticks]
                vals = [float(x.replace("−", "-")) for x in labels_]
                diffs = {round(b - a, 6) for a, b in zip(vals, vals[1:])}
                self.assertEqual(diffs, {round(step, 6)}, labels_)

    def test_every_chart_ticks_evenly_at_every_range(self):
        """Every curated chart of every fixture, at 24 h, 7 d and 30 d, wall and phone: even, round ticks."""
        for fixture in ("sp_like", "maintenance_due"):
            hub = hubdata.FixtureHub(fixture, now=NOW)
            view = hub.view(ADMIN)
            for a in view["appliances"]:
                for rng in ("24h", "7d", "30d"):
                    for width, phone in ((1600, False), (390, True)):
                        for o in charts.render_all(hub, a, view, rng, width, phone):
                            if o["empty"]:
                                continue
                            for cls in ("ax", "ax2"):
                                with self.subTest(fixture=fixture, key=a["key"], chart=o["id"], range=rng,
                                                  phone=phone, axis=cls):
                                    found = re.findall(rf'<text class="{cls}" x="[\d.]+" y="([\d.]+)" text-anchor="(?:end|start)"[^>]*>([^<]+)<', o["svg"])
                                    nums = [float(re.sub(r"[^\d.\-]", "", t.replace("−", "-"))) for _y, t in found]
                                    if len(nums) < 2:
                                        continue
                                    nums.sort()
                                    diffs = {round(b - a2, 6) for a2, b in zip(nums, nums[1:])}
                                    self.assertEqual(len(diffs), 1, [t for _y, t in found])

    def test_gap_tags_sit_above_the_plot_centred_and_inside(self):
        """Rule 54: one "No data" tag per gap, just above the plot, centred on the gap even when the gap is
        narrower than the word, pushed back inside the plot edges, at axis text size. Never a tooltip."""
        x0, x1, font = 60.0, 800.0, 16
        tags = charts.gap_tags([(100, 104), (400, 600), (55, 58), (796, 800)], x0, x1, font)
        self.assertEqual(len(tags), 4)
        for t in tags:
            self.assertGreaterEqual(t["x"], x0)
            self.assertLessEqual(t["x"] + t["w"], x1)
            self.assertGreater(t["w"], 4, "wider than a narrow gap")
        self.assertAlmostEqual(tags[0]["cx"], 102)
        self.assertAlmostEqual(tags[1]["cx"], 500)
        self.assertEqual(tags[2]["x"], x0)
        self.assertEqual(tags[3]["x"] + tags[3]["w"], x1)

        class Hub:
            def __init__(self, holes):
                self.holes = holes

            def series(self, key, sensor, since, until, step):
                out = []
                for i in range(int((until - since).total_seconds() // step) + 1):
                    t = since.timestamp() + i * step
                    hole = any(h0 <= i < h1 for h0, h1 in self.holes)
                    out.append([t, None if hole else 3.0 + i % 4])
                return out

            def segments(self, *a):
                return []

            def feeds(self, *a):
                return []
        a = {"key": "k", "type": "heat_pump/1", "values": reported("heat_pump/1"), "history": {}}
        view = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [a]}
        for width, phone in ((1600, False), (820, False), (390, True)):
            with self.subTest(width=width, phone=phone):
                out = charts.render(Hub([(20, 22), (100, 130)]), a, view, "outdoor", "24h", width, phone)
                svg = out["svg"]
                self.assertNotIn("<title", svg)
                tags = re.findall(r'<g class="gaptag"><rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"'
                                  r'[^>]*/><text class="gapt" x="([\d.]+)"[^>]*font-size="(\d+)">No data<', svg)
                self.assertEqual(len(tags), 2, "one tag per gap")
                gx0 = float(re.search(r'data-x0="([\d.]+)"', svg).group(1))
                gx1 = float(re.search(r'data-x1="([\d.]+)"', svg).group(1))
                grid = [float(y) for y in re.findall(r'<line class="gl" [^>]*y1="([\d.]+)"', svg)]
                top_tick = [float(y) for y in re.findall(r'<text class="ax" x="[\d.]+" y="([\d.]+)" text-anchor="end"', svg)]
                y_top = min(grid)
                axis_font = 14 if phone else 16
                for x, y, w, h, _cx, size in tags:
                    self.assertEqual(int(size), axis_font)
                    self.assertGreaterEqual(float(x), gx0)
                    self.assertLessEqual(float(x) + float(w), gx1 + 0.1)
                    self.assertLessEqual(float(y) + float(h), y_top, "above the plot")
                    self.assertGreaterEqual(float(y), 0)
                    self.assertLess(float(y) + float(h), min(top_tick) - axis_font * 0.72 + 0.1,
                                    "clear of the top tick label")
                for m in re.finditer(r'<text class="lab\d" x="[\d.]+" y="([\d.]+)"', svg):
                    ly = float(m.group(1))
                    if ly < y_top:  # a legend above the plot (phone): above the tag row, and 8 px off the top tick
                        self.assertLess(ly, min(float(t[1]) for t in tags), "the tag row is between legend and plot")
                        self.assertGreaterEqual(min(top_tick) - axis_font * 0.72 - (ly + 15 * 0.25), 8)
                # A tap anywhere in the gap reads "<time> · No data".
                x_hole = (float(tags[1][4]))
                best = min(out["points"], key=lambda p: abs(p["x"] - x_hole))
                self.assertRegex(best["t"], r"^\d{1,2}:\d\d [AP]M · No data$")

    def test_phone_legend_keeps_clear_of_the_top_tick_without_gaps(self):
        a = {"key": "k", "type": "heat_pump/1", "values": reported("heat_pump/1"), "history": {}}
        view = {"now": NOW, "tz": "America/Vancouver", "units": "metric", "appliances": [a]}
        svg = charts.render(self.hub(lambda s, u, st: [[s.timestamp() + i * st, -4 + i % 7] for i in range(300)]),
                            a, view, "outdoor", "24h", 390, True)["svg"]
        ly = max(float(y) for y in re.findall(r'<text class="lab\d" x="[\d.]+" y="([\d.]+)"', svg))
        tick = min(float(y) for y in re.findall(r'<text class="ax" x="[\d.]+" y="([\d.]+)" text-anchor="end"', svg))
        self.assertGreaterEqual((tick - 14 * 0.72) - (ly + 15 * 0.25), 8)

    def test_approximate_readings_stay_approximate_at_the_line_end(self):
        hub = hubdata.FixtureHub("sp_like", now=NOW)
        view = hub.view(ADMIN)
        out = charts.render(hub, present.find(view, "rheem-wh"), view, "tank", "24h", 1200)
        self.assertIn("Hot water about 70%", visible_text(out["svg"]))
        self.assertRegex(out["points"][-1]["t"], r"Hot water \d+% ", "the tap readout stays exact")
        self.assertNotIn("about", out["points"][-1]["t"])


class GenericContracts(SimpleTestCase):
    """The pages follow what an appliance declares and reports, per contract, never one vendor's model."""

    def setUp(self):
        self.factory = SessionRequestFactory()

    def _page(self, view, name, role, *args, **query):
        request = self.factory.get("/", query)
        request.user = ADMIN_USER if role == ADMIN else GUEST_USER
        request.bdh_fixture, request.bdh_now = name, NOW
        resp = view(request, *args)
        self.assertEqual(resp.status_code, 200, f"{view.__name__} {name} {role} {args}")
        return resp.content.decode()

    def test_mode_buttons_are_the_declared_modes(self):
        body = self._page(views.detail, "other_vendor_heater", ADMIN, "tankco-wh")
        seg = re.findall(r'class="ha-seg[^"]*"[\s\S]*?</div>', body)[0]
        # Its two contract modes in our order, then the connector's own Boost, with the connector's words.
        self.assertEqual(re.findall(r'data-value="([^"]+)"', seg), ["electric", "off", "boost"])
        self.assertIn("Boost", visible_text(seg))
        self.assertIn("Both elements for an hour, then back to Electric.", visible_text(body))
        for hybrid in ("Heat pump", "High demand", "Eco", "Heat pump first"):
            self.assertNotIn(hybrid, visible_text(body))
        # The hybrid heater still gets all five, in the usual order, with their lines.
        sp = self._page(views.detail, "sp_like", ADMIN, "rheem-wh")
        seg = re.findall(r'class="ha-seg[^"]*"[\s\S]*?</div>', sp)[0]
        self.assertEqual(re.findall(r'data-value="([^"]+)"', seg), list(labels.MODE_ORDER))
        self.assertIn("Heat pump first, elements when needed.", visible_text(sp))

    def test_the_connectors_mode_words_win(self):
        ctl = {"values": ["eco", "electric", {"id": "boost", "label": "Boost", "description": "Fast."}, "night_saver"],
               "labels": {"eco": {"label": "Efficiency", "description": "Theirs."}, "electric": "Resistance"}}
        opts = present.mode_options("water_heater/1", ctl, "boost")
        self.assertEqual([(o["value"], o["label"], o["line"]) for o in opts],
                         [("eco", "Efficiency", "Theirs."), ("electric", "Resistance", labels.MODE_LINES["electric"]),
                          ("boost", "Boost", "Fast."), ("night_saver", "Night saver", "")])
        a = {"controls": {"mode": ctl}}
        self.assertEqual(present.mode_word(a, "boost"), "Boost")
        self.assertEqual(present.mode_word(a, "eco"), "Efficiency")
        self.assertEqual(present.mode_word({}, "eco"), "Eco")
        self.assertEqual(present.mode_word({}, "night_saver"), "Night saver")
        # Everywhere a mode is named: the card, Now, the readings, the chart band.
        view = hubdata.FixtureHub("other_vendor_heater", now=NOW).view(ADMIN)
        heater = dict(present.find(view, "tankco-wh"))
        heater["values"] = dict(heater["values"], mode_setting={"value": "boost", "at": NOW}, mode={"value": "boost", "at": NOW})
        u = hub_units.units("imperial")
        self.assertEqual(present.card_facts(heater, u, TZ)[0]["value"], "Boost")
        self.assertIn("Boost", [r["value"] for r in present.readings(heater, u, TZ, NOW)])
        self.assertEqual(charts._band_word("mode_setting", "boost", heater), "Boost")

    def test_extension_readings_show_with_the_connectors_words_and_units(self):
        view = hubdata.FixtureHub("other_vendor_heater", now=NOW).view(ADMIN)
        a = present.find(view, "tankco-wh")
        rows = {r["label"]: r["value"] for r in present.readings(a, hub_units.units("imperial"), TZ, NOW)}
        self.assertEqual(rows["Anode rod"], "82%")
        self.assertEqual(rows["Cold water in"], "49°F", "a °C reading goes through the hub's units, whole like ours")
        self.assertEqual(rows["Boost minutes left"], "—", "no label: its name in words, without the owner prefix")
        metric = {r["label"]: r["value"] for r in present.readings(a, hub_units.units("metric"), TZ, NOW)}
        self.assertEqual(metric["Cold water in"], "10°C")
        body = visible_text(self._page(views.detail, "other_vendor_heater", ADMIN, "tankco-wh"))
        for text in ("Anode rod", "Cold water in", "Boost minutes left"):
            self.assertIn(text, body)
        self.assertNotIn("tankco_", body.lower(), "never a raw sensor key (the connector's name and model may show)")
        self.assertNotIn("Other reading", body)
        # No charts for extension readings yet.
        self.assertFalse({n for c in charts.specs_for(a) for names, _ in c.get("lines", ()) for n in names
                          if n.startswith("tankco_")})

    def test_health_is_the_connectors_never_the_apps(self):
        """The app renders the hub's verdict, headline, steps and guide; it never decides health from readings
        or vendor knowledge. Wild readings leave the pill and headline alone; the connector's incident words,
        steps and guide are shown as sent."""
        from home_appliances import present as p

        src = pathlib.Path(p.__file__).read_text(encoding="utf-8")
        for pattern, why in ((r"\bE\d{2,3}\b", "a vendor fault code"), (r"https?://", "a URL (guides come from the hub)"),
                             (r"(?i)\b(filter|strainer|anode|descal\w*|desiccant|leak|legionella)\b",
                              "upkeep knowledge (the connector's knowledge pack says it)"),
                             (r"""(alarm_codes|fault_codes)["']\s*\)?\s*(?:\)|\])?\s*(?:==|in\b|!=|and|or|if)""",
                              "a verdict from fault codes")):
            self.assertNotRegex(src, pattern, why)
        raw = json.loads((hubdata.FIXTURE_DIR / "sp_like.json").read_text(encoding="utf-8"))
        for a in raw["appliances"]:
            a["values"] = dict(a.get("values") or {}, alarm_codes=[["E07", "E99"], "-1m"], fault_codes=[["F1"], "-1m"],
                               food_low=[True, "-1m"], online=[True, "-1m"])
            a["verdict"], a["headline"] = "good", "Connector says fine."
            a["incidents"] = [{"id": 1, "severity": "check", "title": "Zorp the frobnicator",
                               "headline": "Zorp it.", "text": "Their words.", "steps": ["One.", "Two."],
                               "guide": {"title": "Zorping", "url": "https://example.invalid/zorp", "args": ["x"]},
                               "ackable": True}] if a["key"] == "rheem-wh" else []
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as d, mock.patch.object(hubdata, "FIXTURE_DIR", pathlib.Path(d)):
            (pathlib.Path(d) / "wild.json").write_text(json.dumps(raw), encoding="utf-8")
            view = hubdata.FixtureHub("wild", now=NOW).view(ADMIN)
            for a in view["appliances"]:
                if a["key"] == "rheem-wh":
                    continue
                c = present.card(a, view, hub_units.units("metric"), TZ, ADMIN)
                self.assertEqual(c["pill"]["cls"], "good", a["key"])
                self.assertEqual(c["headline"], "Connector says fine.", a["key"])
            body = self._page(views.detail, "wild", ADMIN, "rheem-wh")
            text = visible_text(body)
            for words in ("Zorp the frobnicator", "Their words.", "One.", "Two.", "Zorping"):
                self.assertIn(words, text)

    def test_an_unknown_mode_gets_plain_words_and_still_works(self):
        opts = present.mode_options("water_heater/1", {"values": ["off", "turbo_boost", {"id": "vac", "label": "Away"}]},
                                    "turbo_boost")
        self.assertEqual([(o["value"], o["label"], o["line"], o["reported"]) for o in opts],
                         [("off", "Off", labels.MODE_LINES.get("off", ""), False),
                          ("turbo_boost", labels.words("turbo_boost"), "", True), ("vac", "Away", "", False)])
        # No declared list: the contract's own enum (water_heater/1 names the five modes).
        self.assertEqual([o["value"] for o in present.mode_options("water_heater/1", {}, None)], list(labels.MODE_ORDER))

    def test_wall_band_word_sits_in_the_end_label_column(self):
        """Wall: a last segment too short for its word puts the word at the line labels' x, centred on the band,
        with no extra height and nothing drawn below the band (ux §4)."""
        hub = hubdata.FixtureHub("sp_like", now=NOW)
        view = hub.view(ADMIN)
        a = present.find(view, "rheem-wh")
        for width in (1920, 1280):
            with self.subTest(width=width):
                svg = charts.render(hub, a, view, "tank", "24h", width, False)["svg"]
                height = float(re.search(r'<svg[^>]* height="([\d.]+)"', svg).group(1))
                lab = re.search(r'<text class="lab1" x="([\d.]+)"', svg)
                be = re.search(r'<text class="bt be" x="([\d.]+)" y="([\d.]+)"[^>]*font-size="16"[^>]*>Electric<', svg)
                self.assertIsNotNone(be, "the word isn't in the end-label column")
                self.assertGreaterEqual(float(be.group(1)), float(lab.group(1)) - 0.5)
                band_y, band_h = map(float, re.search(r'<rect x="[\d.]+" y="([\d.]+)" width="[\d.]+" height="(30)" fill=', svg).groups())
                self.assertTrue(band_y < float(be.group(2)) < band_y + band_h, "centred on the band")
                self.assertNotIn("bt bu", svg)
                below = [float(y) for y in re.findall(r'<text[^>]* y="([\d.]+)"', svg) if float(y) > band_y + band_h + 1]
                self.assertEqual(below, [], "nothing is drawn below the band")
                self.assertLessEqual(band_y + band_h, height)
                self.assertLess(height - (band_y + band_h), charts.UNDER_H, "no extra height on the wall")

    def test_two_connector_modes_get_two_colours(self):
        hub = hubdata.FixtureHub("two_custom_modes", now=NOW)
        a = present.find(hub.view(ADMIN), "tankco-wh")
        segs = hub.segments("tankco-wh", "mode_setting", NOW - timedelta(days=1), NOW)
        pal = charts.band_palette(a, "mode_setting", segs)
        self.assertNotEqual(pal["boost"], pal["holiday"])
        self.assertEqual(len(set(pal.values())), len(pal), f"two values share a colour: {pal}")
        self.assertIn(pal["boost"], labels.BAND_FALLBACK)
        self.assertEqual(pal["electric"], labels.BAND_COLOURS["electric"])
        self.assertEqual(pal["boost"], labels.BAND_FALLBACK[0], "the declared order picks the colours")
        svg = "".join(o.get("svg") or "" for o in charts.render_all(hub, a, hub.view(ADMIN), "24h", 1600))
        for c in (pal["boost"], pal["holiday"]):
            self.assertIn(f'fill="{c}"', svg)

    def test_a_short_last_segment_never_paints_over_the_band(self):
        """At phone width, the current value's word goes under the band when its segment is too short for it,
        so an older segment that ends within the word's width (the Boost hour) is still drawn and visible."""
        since = NOW - timedelta(days=1)
        t = lambda h: (NOW - timedelta(hours=h)).timestamp()  # noqa: E731
        f = {"x0": 50, "x1": 382}
        segs = [[since.timestamp(), t(5), "electric"], [t(5), t(4), "boost"], [t(4), NOW.timestamp(), "electric"]]
        a = hubdata.FixtureHub("other_vendor_heater", now=NOW).view(ADMIN)["appliances"][0]
        svg, extra = charts._band_svg(segs, since, NOW, f, 300, 26, "mode_setting", True, a)
        rects = re.findall(r'<rect x="([\d.]+)" y="300" width="([\d.]+)"', svg)
        self.assertEqual(len(rects), 3, f"one rect per segment and no tag over them: {rects}")
        bx, bw = map(float, rects[1])
        self.assertGreater(bw, 5, "the Boost hour is drawn")
        self.assertTrue(all(float(x) + float(w) <= bx + 0.2 or float(x) >= bx + bw - 0.2
                            for x, w in (rects[0], rects[2])), "nothing else covers the Boost hour")
        self.assertEqual(extra, charts.UNDER_H)
        under = re.search(r'<text class="bt bu" x="([\d.]+)" y="([\d.]+)"[^>]*>Electric<', svg)
        self.assertIsNotNone(under, "the word goes under the band")
        self.assertGreater(float(under.group(2)), 300 + 26)
        self.assertAlmostEqual(float(under.group(1)), f["x1"])
        # Wide enough for its word: on the band as before, no extra height.
        svg, extra = charts._band_svg(segs, since, NOW, {"x0": 62, "x1": 1600}, 300, 30, "mode_setting", False, a)
        self.assertEqual(extra, 0)
        self.assertNotIn("bt bu", svg)

    def test_mode_words_are_generic(self):
        self.assertEqual(labels.MODE_WORDS["eco"], "Eco")
        src = "\n".join(f.read_text(encoding="utf-8") for f in pathlib.Path(views.__file__).parent.rglob("*")
                        if f.suffix in (".py", ".html", ".js") and "tests" not in f.parts)
        for vendor in ("Energy Saver", "Rheem", "ProTerra", "EcoNet", "Arctic", "Govee", "PetKit", "TankCo"):
            self.assertNotIn(vendor, src, f"vendor wording {vendor!r} in the app; it belongs in fixtures/connectors")

    def test_setpoint_grid_falls_back_to_the_contract_range(self):
        self.assertEqual(present.setpoint_grid("water_heater/1", {}), (40, 70, 0.5))
        self.assertEqual(present.setpoint_grid("water_heater/1", {"min": 45, "max": 55}), (45, 55, 0.5))
        self.assertEqual(present.setpoint_grid("water_heater/1", {"grid": {"lo": 43.333333, "hi": 60.0, "step": 0.555556}}),
                         (43.333333, 60.0, 0.555556))

    def test_a_whole_fahrenheit_grid_steps_one_degree(self):
        u = hub_units.units("imperial")
        texts = [t for _c, t in present.setpoint_stops(43.333333, 60.0, 0.555556, u)]
        self.assertEqual(texts, [f"{f}°F" for f in range(110, 141)])

    def test_a_tap_from_any_reported_set_point_changes_the_text(self):
        """Whatever the heater reports (on its own grid, in its own unit), the stepper starts on the stop that
        reads the same, and + / − (app.js: the next stop past it) always lands on a different text."""
        for system in ("metric", "imperial"):
            u = hub_units.units(system)
            for grid in ((43.5, 60, 0.5), (43.333333, 60.0, 0.555556), (40, 70, 0.5)):
                stops = present.setpoint_stops(*grid, u)
                for reported in [grid[0] + i * 0.137 for i in range(int((grid[1] - grid[0]) / 0.137))]:
                    with self.subTest(system=system, grid=grid, reported=reported):
                        cur = present.snap_to_stop(reported, stops)
                        here = next(t for c, t in stops if c == cur)
                        self.assertEqual(here, present.setpoint_parts(cur, u)[0] + u.temp_unit)
                        up = next((t for c, t in stops if c > cur + 1e-9), None)
                        down = next((t for c, t in reversed(stops) if c < cur - 1e-9), None)
                        for t in (up, down):
                            self.assertNotEqual(t, here)
        body = self._page(views.detail, "other_vendor_heater", ADMIN, "tankco-wh")
        st = re.search(r'class="ha-stepper"[^>]*data-value="([^"]+)"[^>]*data-stops="([^"]+)"', body)
        stops = json.loads(html.unescape(st.group(2)))
        self.assertIn(float(st.group(1)), [c for c, _t in stops], "the stepper starts on a stop")

    def test_the_other_vendors_heater_reads_from_its_tank(self):
        body = visible_text(self._page(views.detail, "other_vendor_heater", ADMIN, "tankco-wh"))
        self.assertNotIn("hot water", body.lower().replace("no hot water", ""))
        self.assertNotIn("Vacation", body)
        self.assertIn("°F", body)
        a = present.find(hubdata.FixtureHub("other_vendor_heater", now=NOW).view(ADMIN), "tankco-wh")
        self.assertNotIn("Tank", [f["label"] for f in present.now_facts(a, hub_units.units("imperial"), TZ)],
                         "the tank is the big reading already; no second Tank cell")
        ov = self._page(views.index, "other_vendor_heater", ADMIN)
        self.assertIn('data-guard-history="tankco-wh"', ov, "the card's sparkline falls back to the tank")
        self.assertIn("tank", visible_text(ov))
        card = present.card(present.find(hubdata.FixtureHub("other_vendor_heater", now=NOW).view(ADMIN), "tankco-wh"),
                            hubdata.FixtureHub("other_vendor_heater", now=NOW).view(ADMIN),
                            hub_units.units("imperial"), TZ, ADMIN)
        self.assertEqual(card["spark"], "upper_tank_temp")

    def test_a_minimal_heat_pump_shows_only_what_it_reports(self):
        body = self._page(views.detail, "minimal_heat_pump", ADMIN, "minimal-hp", tab="history")
        text = visible_text(body)
        for gone in ("Efficiency", "Power", "Outdoor", "Flow", "Heat out", "Water in"):
            self.assertNotIn(gone, text)
        self.assertIn("Water out", text)
        ids = [c["id"] for c in charts.chart_list(present.find(hubdata.FixtureHub("minimal_heat_pump", now=NOW).view(ADMIN),
                                                                            "minimal-hp"))]
        self.assertEqual(len(ids), 1, ids)

    #: Markup that must never render empty (an empty section is a missing reading's leftover).
    EMPTY = re.compile(r'<(dl|ul|ol|section|fieldset)\b([^>]*class="[^"]*\bha-[^"]*"[^>]*)>\s*</\1>')

    def _variants(self):
        """For each contract: one fixture appliance with only the contract's required readings, and one per
        optional reading or control taken away."""
        from bdh_sdk import appliance_contracts as ac

        raw = json.loads((hubdata.FIXTURE_DIR / "sp_like.json").read_text(encoding="utf-8"))
        out = {}
        for a in raw["appliances"]:
            c = ac.BASE[a["type"]]
            required = {s for s, d in c.sensors.items() if d.required}
            values = a.get("values") or {}
            out[f"{a['key']}--required"] = dict(a, values={s: v for s, v in values.items() if s in required},
                                                controls={}, override=None)
            for s in sorted(set(values) - required):
                out[f"{a['key']}--no-{s}"] = dict(a, values={k: v for k, v in values.items() if k != s})
            for name in sorted(a.get("controls") or {}):
                out[f"{a['key']}--noctl-{name}"] = dict(a, controls={k: v for k, v in a["controls"].items() if k != name})
        return raw, out

    def test_every_page_renders_with_any_optional_reading_missing(self):
        import tempfile
        from unittest import mock

        raw, variants = self._variants()
        self.assertGreater(len(variants), 20)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(hubdata, "FIXTURE_DIR", pathlib.Path(d)):
            for name, a in variants.items():
                fx = dict(raw, appliances=[a])
                (pathlib.Path(d) / f"{name}.json").write_text(json.dumps(fx), encoding="utf-8")
            for name, a in variants.items():
                key = a["key"]
                for role in (ADMIN, GUEST):
                    if role == GUEST and not a.get("guest_shared"):
                        continue
                    with self.subTest(variant=name, role=role):
                        pages = [self._page(views.index, name, role),
                                 self._page(views.detail, name, role, key),
                                 self._page(views.detail, name, role, key, tab="history")]
                        if role == ADMIN:
                            pages += [self._page(views.changes, name, role, key),
                                      self._page(views.details, name, role, key)]
                        for body in pages:
                            self.assertIsNone(self.EMPTY.search(body), f"{name}: empty section")
                            text = visible_text(body)
                            for junk in ("None", "nan", "{}", "[]", "undefined"):
                                self.assertNotRegex(text, rf"(?<![\w-]){re.escape(junk)}(?![\w-])", f"{name}: {junk}")
                        hub = hubdata.FixtureHub(name, now=NOW)
                        view = hub.view(role)
                        found = present.find(view, key)
                        reported = set(found.get("values") or {})
                        for spec in charts.specs_for(found):
                            for names, _lbl in spec.get("lines", ()):
                                self.assertTrue(set(names) & reported, f"{name}: a line for {names} it doesn't report")
                        out = charts.render_all(hub, found, view, "24h", 900)
                        for o in out:
                            self.assertTrue(o["svg"] or o["note"], f"{name}: chart {o['title']} has neither")

class Words(SimpleTestCase):
    def test_every_contract_sensor_has_a_label(self):
        from bdh_sdk import appliances as ap

        for contract in labels.SENSOR_LABELS:
            for sensor in ap.get_type(contract).sensors:
                with self.subTest(contract=contract, sensor=sensor):
                    self.assertIn(sensor, labels.SENSOR_LABELS[contract])
                    self.assertNotEqual(labels.label(contract, sensor), "Other reading")

    def test_words_never_show_underscores(self):
        for v in ("hot_water", "anti_legionella", "x_y_z"):
            self.assertNotIn("_", labels.words(v))

    def test_value_text_units(self):
        from bdh_sdk import units as hub_units

        m, i = hub_units.units("metric"), hub_units.units("imperial")
        self.assertEqual(present.value_text("heat_pump/1", "outdoor_temp", -6.5, m), "−6°C")
        self.assertEqual(present.value_text("heat_pump/1", "outdoor_temp", -6.5, i), "20°F")
        self.assertEqual(present.value_text("heat_pump/1", "power_w", 2150, m), "2.1 kW")
        self.assertEqual(present.value_text("heat_pump/1", "cop", None, m), "—")
        self.assertEqual(present.value_text("heat_pump/1", "fault_codes", [], m), "Clear")


class Styles(SimpleTestCase):
    def test_every_list_resets_the_sdk_li_style(self):
        """The SDK base.css styles every <li> as a centred flex box (its menu); a list of ours that doesn't reset
        it renders centred with no numbers (the How-to steps did). Every ul/ol class needs its own li rule."""
        root = pathlib.Path(views.__file__).parent
        css = (root / "static/home_appliances/app.css").read_text(encoding="utf-8")
        found = 0
        for tpl in (root / "templates/home_appliances").glob("*.html"):
            for cls in re.findall(r'<(?:ul|ol) class="([\w-]+)', tpl.read_text(encoding="utf-8")):
                found += 1
                rule = re.search(r"\." + re.escape(cls) + r" li \{([^}]*)\}", css)
                self.assertIsNotNone(rule, f"{tpl.name}: .{cls} li has no rule")
                for prop in ("display:", "flex:", "min-width:", "text-align:"):
                    self.assertIn(prop, rule.group(1), f".{cls} li must reset {prop}")
        self.assertGreater(found, 0)
        for tpl in (root / "templates/home_appliances").glob("*.html"):
            self.assertNotRegex(tpl.read_text(encoding="utf-8"), r"<(?:ul|ol)(?: |>)(?!class=)", f"{tpl.name}: a list with no class")


    def test_sentence_and_link_are_one_run_of_text(self):
        """A bare sentence then a 48 px link inside the flex .ha-cardline wrapped as two blocks with a gap
        on phones (the feeder's "…are in / Open PetKit ›"). Text + link rows must use the inline .ha-vendor."""
        root = pathlib.Path(views.__file__).parent
        for tpl in (root / "templates/home_appliances").glob("*.html"):
            for m in re.finditer(r'class="ha-cardline( [\w -]+)?">\{\{ [\w.]+ \}\} \{% include "home_appliances/_nav',
                                 tpl.read_text(encoding="utf-8")):
                self.assertIn("ha-vendor", m.group(1) or "", f"{tpl.name}: {m.group(0)}")
        css = (root / "static/home_appliances/app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.ha-cardline\.ha-vendor \{ display: block; \}")


class Manifest(SimpleTestCase):
    def test_plugin_importable_and_permissions_valid(self):
        assert_plugin_importable("home_appliances.plugin")
        for p in spec.permissions:
            with self.subTest(permission=p):
                self.assertTrue(valid_permission(p), p)
        self.assertNotIn("appliances.control:*", spec.permissions)
        self.assertEqual((spec.lifecycle, spec.memory_mb, spec.network), ("on_demand", 128, "none"))


class Hubdata(SimpleTestCase):
    def test_fixture_history_is_physically_plausible(self):
        """Only temperatures may go below zero in fixture history (HP2's idle heat out drew a −50 W axis)."""
        for name in hubdata.fixture_names():
            if name == "hub_down":
                continue
            hub = hubdata.FixtureHub(name)
            view = hub.view(ADMIN)
            for a in view["appliances"]:
                for sensor, cur in (hub._appliance(a["key"]).get("values") or {}).items():
                    if not cur or labels.SENSOR_KIND.get(sensor) == "temp" or isinstance(cur[0], bool) or not isinstance(cur[0], (int, float)) or cur[0] < 0:
                        continue
                    pts = hub.series(a["key"], sensor, view["now"] - timedelta(days=30), view["now"], 3600)
                    low = min((v for _, v in pts if v is not None), default=0)
                    self.assertGreaterEqual(low, 0, f"{name}/{a['key']}/{sensor}")

    def test_segments_from_points(self):
        segs = hubdata.segments_from_points([[100, "eco"], [200, "eco"], [300, "off"]], 50, 1000, 400)
        self.assertEqual(segs[0], [50, 100, None])
        self.assertEqual(segs[1], [100, 300, "eco"])
        self.assertEqual(segs[-2], [300, 700, "off"], "a reading holds only while fresh")
        self.assertEqual(segs[-1], [700, 1000, None])
        self.assertEqual(hubdata.segments_from_points([], 0, 10, 5), [[0, 10, None]])
        stale = hubdata.segments_from_points([[0, True]], 0, 1000, 100)
        self.assertEqual(stale, [[0, 100, True], [100, 1000, None]])

    def test_pair_feeds_dedupes_equal_reports(self):
        fed = [[10, 1000], [20, 1000], [30, 2000], [40, None]]
        portions = [[11, 2], [31, 3]]
        self.assertEqual(hubdata.pair_feeds(fed, portions), [[1000, 2], [2000, 3]])

    def test_guest_projection_drops_hub_text_and_unsafe_types(self):
        view = hubdata.FixtureHub("sp_like", now=NOW).view(GUEST)
        dumped = json.dumps(view, default=str)
        for word in ("Water flow is lower", "identity", "changes", "override", "recent_events", "rheem-wh", "found"):
            if word == "found":
                self.assertEqual(view["found"], [])
                continue
            self.assertNotIn(word, dumped)


class FakeClock:
    """A monotonic clock that only moves when someone sleeps on it."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class HubBucket:
    """The hub's ``appliances.history`` limiter as PR2 runs it (broker/ratelimit.py: 1/s, burst 5)."""

    def __init__(self, clock, tokens=5.0, rate=1.0, burst=5.0):
        self.clock, self.tokens, self.rate, self.burst, self.last = clock, tokens, rate, burst, clock()
        self.refused = []

    def wrap(self, op):
        from bdh_sdk.testing.appliances import FakeHubError

        def guarded(p):
            now = self.clock()
            self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
            self.last = now
            if self.tokens < 1:
                self.refused.append(p["sensor"])
                raise FakeHubError("rate_limited", "slow down")
            self.tokens -= 1
            return op(p)
        return guarded


class HistoryBudgetTests(SimpleTestCase):
    def test_burst_then_one_a_second_then_refuse(self):
        clock = FakeClock()
        budget = hubdata.HistoryBudget(clock=clock, sleep=clock.sleep)
        for _ in range(5):
            budget.take()
        self.assertEqual(clock(), 1000.0, "the burst costs no waiting")
        budget.take()
        self.assertAlmostEqual(clock(), 1001.0, msg="the sixth waits one second")
        with self.assertRaises(hubdata.Throttled):
            budget.take(max_wait=0)
        clock.sleep(10)
        for _ in range(5):
            budget.take(max_wait=0)
        with self.assertRaises(hubdata.Throttled):
            budget.take(max_wait=0)

    def test_concurrent_callers_book_their_wait_in_turn(self):
        """Debt booked under the lock: a caller arriving behind a waiting one waits longer, and past MAX_WAIT it
        is refused at once rather than queueing behind a slow page."""
        clock = FakeClock()
        waits = []
        budget = hubdata.HistoryBudget(clock=clock, sleep=waits.append)  # the clock doesn't move: all "concurrent"
        for _ in range(5):
            budget.take()
        budget.take()
        with self.assertRaises(hubdata.Throttled):
            budget.take()  # would need 2 s > MAX_WAIT 1.5
        self.assertEqual(waits, [1.0])


class LiveHubTests(SimpleTestCase):
    def live(self, fake, bucket_tokens=5.0, budget=None):
        clock = FakeClock()
        bucket = HubBucket(clock, tokens=bucket_tokens)
        fake._op_history = bucket.wrap(fake._op_history)
        from django.utils import timezone

        live = hubdata.LiveHub(now=timezone.now(), budget=budget or hubdata.HistoryBudget(clock=clock, sleep=clock.sleep))
        return live, bucket, clock

    def heat_pump(self, fake):
        sensors = {"online": True, "outlet_temp": 45.0, "inlet_temp": 40.0, "outdoor_temp": -3.0, "power_w": 900.0,
                   "heat_out_w": 2900.0, "cop": 3.2}
        fake.add("hp", "heat_pump/1", "Heat pump", values=sensors)
        t0 = fake.now() - 3600
        hist = fake.appliances["hp"]["history"]
        for i in range(60):
            for name, v in sensors.items():
                if name != "online":
                    hist.append((t0 + i * 60, name, v + i % 5))

    def test_a_heat_pump_page_fits_the_hub_limit(self):
        from bdh_sdk.testing import install_fake_appliances

        with install_fake_appliances(app_id="home_appliances") as fake:
            self.heat_pump(fake)
            live, bucket, clock = self.live(fake)
            view = live.view(ADMIN)
            a = present.find(view, "hp")
            out = charts.render_all(live, a, view, "24h", 900)
            self.assertEqual(bucket.refused, [], "the app never runs into the hub's limit")
            self.assertTrue(all(not o["retry"] for o in out))
            self.assertTrue(all(o["svg"].startswith("<svg") for o in out), [o["id"] for o in out if not o["svg"]])
            self.assertAlmostEqual(clock() - 1000.0, 1.0, msg="six series: five at once, the sixth a second later")
            # A second page straight after waits its turn instead of being refused.
            charts.render_all(live, a, view, "7d", 900)
            self.assertEqual(bucket.refused, [])

    def test_a_refusal_blanks_only_its_own_chart(self):
        """Another tab (or a restart) spent the hub's bucket: the refused series' charts say "Couldn't load just now"
        with a retry; the others still draw."""
        from bdh_sdk.testing import install_fake_appliances

        with install_fake_appliances(app_id="home_appliances") as fake:
            self.heat_pump(fake)
            live, bucket, _ = self.live(fake, bucket_tokens=2.0)
            view = live.view(ADMIN)
            a = present.find(view, "hp")
            out = {o["id"]: o for o in charts.render_all(live, a, view, "24h", 900)}
            self.assertTrue(bucket.refused)
            for o in out.values():
                lines = next(c for c in charts.CHARTS["heat_pump/1"] if c["id"] == o["id"])["lines"]
                hit = any(s in bucket.refused for names, _ in lines for s in names)
                with self.subTest(chart=o["id"]):
                    if hit and not o["svg"]:
                        self.assertEqual((o["retry"], o["note"], o["points"]), (True, charts.THROTTLED, []))
                    else:
                        self.assertFalse(o["retry"])
            self.assertTrue(any(o["retry"] for o in out.values()))
            self.assertTrue(any(o["svg"] for o in out.values()), "one refusal doesn't blank the page")

    def test_a_drained_app_budget_is_a_retry_not_a_queue(self):
        from bdh_sdk.testing import install_fake_appliances

        with install_fake_appliances(app_id="home_appliances") as fake:
            self.heat_pump(fake)
            waits = []
            budget = hubdata.HistoryBudget(clock=FakeClock(), sleep=waits.append)
            budget.tokens = 0.0
            budget.take()  # someone else is already waiting a second
            live, bucket, _ = self.live(fake, budget=budget)
            view = live.view(ADMIN)
            out = charts.render(live, present.find(view, "hp"), view, "outdoor", "24h", 900)
            self.assertEqual((out["retry"], out["svg"]), (True, ""))
            self.assertEqual(bucket.refused, [], "refused app-side, the hub never saw it")

    def test_revoked_history_is_no_access(self):
        from bdh_sdk.testing import install_fake_appliances

        with install_fake_appliances(app_id="home_appliances", grants=["appliances.read:heat_pump/1",
                                                                       "appliances.history:heat_pump/1"]) as fake:
            fake.add("hp", "heat_pump/1", "Heat pump", values={"online": True, "outdoor_temp": -3.0},
                     connector="arctic")
            live, _, _ = self.live(fake)
            view = live.view(ADMIN)
            a = present.find(view, "hp")
            self.assertIs(live.can_history(a), True)
            fake.grants = ["appliances.read:heat_pump/1"]  # the admin unticked history
            self.assertIs(live.can_history(a), False)
            with self.assertRaises(hubdata.NoAccess):
                charts.render(live, a, view, "outdoor", "24h", 900)
            self.assertIsNone(charts.sparkline(live, a, view, "outdoor_temp"), "a sparkline never draws around a refusal")
            fake.unreachable = True
            self.assertIsNone(live.can_history(a), "can't say is not a refusal")

    def test_live_view_keeps_extends(self):
        from unittest import mock

        class Client:
            def state(self):
                return {"appliances": [{"key": "x", "type": "acme.water_heater/1", "extends": "water_heater/1",
                                        "name": "Tank", "values": {"online": True}, "observed_at": None}]}
        from bdh_sdk import appliances as ap

        live = hubdata.LiveHub()
        with mock.patch.object(ap, "client", Client()):
            a = live.view(ADMIN)["appliances"][0]
        self.assertEqual(a["extends"], "water_heater/1")
        self.assertTrue(hubdata.guest_controls_forbidden(a))

    def test_feeds_go_through_the_budget(self):
        from bdh_sdk.testing import install_fake_appliances

        with install_fake_appliances(app_id="home_appliances") as fake:
            fake.add("pk", "pet_feeder/1", "Feeder", values={"online": True})
            now = fake.now()
            fake.appliances["pk"]["history"] += [(now - 600, "last_fed_at", now - 650), (now - 599, "last_fed_portions", 2)]
            live, bucket, _ = self.live(fake)
            from datetime import timedelta
            got = live.feeds("pk", live.now - timedelta(days=1), live.now)
            self.assertEqual(got, [[now - 650, 2]])
            self.assertEqual(bucket.tokens, 3.0, "two history calls, both counted")

    # -- the original live test --
    def test_live_hub_maps_state_and_history(self):
        from bdh_sdk.testing import install_fake_appliances

        with install_fake_appliances(app_id="home_appliances") as fake:
            fake.add("hp", "heat_pump/1", "Heat pump", values={"online": True, "outdoor_temp": -3.0})
            live = hubdata.LiveHub()
            view = live.view(ADMIN)
            self.assertEqual([a["key"] for a in view["appliances"]], ["hp"])
            self.assertEqual(view["appliances"][0]["verdict"], "good")
            self.assertEqual(live.view(GUEST)["appliances"], [], "no guest sharing app-side until the hub's view op")
            fake.unreachable = True
            with self.assertRaises(hubdata.HubUnavailable):
                live.view(ADMIN)


class HubCantAnswer(SimpleTestCase):
    """No page 500s on a hub that can't answer (app CI's hub_smoke caught ``GET /home_appliances/`` -> 500: the
    SDK's in-process backend raises RuntimeError when there is no broker, and LiveHub caught only HubError).

    Every route x every way the hub can fail to answer, through the real LiveHub and the SDK's real broker
    backend: an op the hub doesn't have (``unknown_op``), the broker refusing the connection, and no broker at
    all. HTML pages render 200 with the hub-down state (admin-only pages stay 404 for guests); the JSON
    endpoints answer their own "can't reach" shapes. A route added later without a row here fails the test."""

    factory = SessionRequestFactory()
    KEY = "hp"
    #: name -> (view, args, method, query): every route in urls.py.
    ROUTES = {
        "home_appliances_index": (views.index, (), "get", {}),
        "home_appliances_detail": (views.detail, (KEY,), "get", {}),
        "home_appliances_changes": (views.changes, (KEY,), "get", {}),
        "home_appliances_details": (views.details, (KEY,), "get", {}),
        "home_appliances_chart": (views.chart, (KEY,), "get", {"range": "24h", "w": "900"}),
        "home_appliances_rev": (views.rev, (), "get", {"keys": KEY, "h": KEY}),
        "home_appliances_action": (views.action, (), "post", {}),
    }
    HTML = {"home_appliances_index", "home_appliances_detail", "home_appliances_changes", "home_appliances_details"}
    ADMIN_ONLY = {"home_appliances_changes", "home_appliances_details"}

    @staticmethod
    def _state():
        import time as _time

        return {"appliances": [{"key": "hp", "type": "heat_pump/1", "name": "Heat pump", "observed_at": _time.time(),
                                "values": {"online": True, "outdoor_temp": -3.0, "outlet_temp": 45.0}}]}

    def backend(self, mode):
        """The SDK's broker backend over a broker that fails the way ``mode`` says (None: no broker at all)."""
        from bdh_sdk import rpc

        if mode == "no_broker":
            return None
        if mode == "refused":
            return rpc.AppliancesBackend(rpc.Client("http://127.0.0.1:1", "t", timeout=0.5, retries=0, backoff=0))
        state = self._state

        class OldHub(rpc.Client):
            """A hub without the op (``history_unknown_op``: state works, every other op is missing)."""

            def call(self, op, payload=None, *, timeout=None, deadline=None):
                if mode == "history_unknown_op" and op == "appliances.state":
                    return state()
                raise rpc.BrokerError(f"unknown op {op}", code="unknown_op", status=404)

        return rpc.AppliancesBackend(OldHub("http://127.0.0.1:1", "t"))

    def call(self, name, role):
        view, args, method, query = self.ROUTES[name]
        if method == "get":
            request = self.factory.get("/", query)
        else:
            request = self.factory.post("/", data="{}", content_type="application/json")
        request.user = ADMIN_USER if role == ADMIN else GUEST_USER
        request._dont_enforce_csrf_checks = True
        try:
            return view(request, *args)
        except Http404:
            return SimpleNamespace(status_code=404, content=b"")

    def run_mode(self, mode):
        from bdh_sdk import appliances as ap

        ap.set_backend(self.backend(mode))
        try:
            for name in self.ROUTES:
                for role in (ADMIN, GUEST):
                    with self.subTest(mode=mode, route=name, role=role):
                        yield name, role, self.call(name, role)
        finally:
            ap.set_backend(None)

    def test_every_route_is_covered(self):
        from home_appliances import urls

        self.assertEqual({p.name for p in urls.urlpatterns}, set(self.ROUTES))

    def test_no_hub_answer_is_ever_a_500(self):
        for mode in ("unknown_op", "refused", "no_broker"):
            for name, role, resp in self.run_mode(mode):
                self.assertNotEqual(resp.status_code, 500)
                if name in self.ADMIN_ONLY and role == GUEST:
                    self.assertEqual(resp.status_code, 404, "admin-only pages don't exist for guests")
                    continue
                if role == GUEST:
                    # SDK 0.66's state can't say what's shared, so the interim guest view never asks the hub:
                    # an empty overview, no appliance pages. Still never a 500.
                    self.assertIn(resp.status_code, (200, 404, 501))
                    continue
                if name in self.HTML:
                    self.assertEqual(resp.status_code, 200)
                    body = resp.content.decode()
                    self.assertIn('data-down="1"', body)
                    self.assertIn("Can't reach the hub right now.", visible_text(body))
                    back = re.search(r'<a class="ha-back" href="([^"]+)">([^<]*)</a>', body)
                    if name == "home_appliances_index":
                        self.assertIsNone(back, "the overview has no way back")
                    else:
                        self.assertIsNotNone(back, "every other page keeps the way back")
                        self.assertEqual(back.group(2), "‹ All appliances")
                        self.assertEqual(back.group(1), reverse("home_appliances_index"))
                elif name == "home_appliances_chart":
                    self.assertEqual(resp.status_code, 503)
                    self.assertIn("error", json.loads(resp.content))
                elif name == "home_appliances_rev":
                    self.assertEqual(resp.status_code, 200)
                    self.assertEqual(json.loads(resp.content)["unreachable"], True)
                else:  # api/action: every write is M8a, plain words
                    self.assertEqual(resp.status_code, 501)

    def test_a_hub_without_history_still_draws_the_pages(self):
        """State answers but history is an op this hub doesn't have: pages draw, charts say they couldn't load,
        and the guard never counts it as a pass."""
        for name, role, resp in self.run_mode("history_unknown_op"):
            if name in self.ADMIN_ONLY and role == GUEST:
                self.assertEqual(resp.status_code, 404)
                continue
            if role == GUEST and name in ("home_appliances_detail", "home_appliances_chart"):
                self.assertEqual(resp.status_code, 404, "nothing is shared with guests on SDK 0.66's state")
                continue
            self.assertNotEqual(resp.status_code, 500)
            if name in self.HTML:
                self.assertEqual(resp.status_code, 200)
                self.assertNotIn('data-down="1"', resp.content.decode())
            elif name == "home_appliances_chart":
                self.assertEqual(resp.status_code, 503)
            elif name == "home_appliances_rev" and role == ADMIN:
                body = json.loads(resp.content)
                self.assertEqual(body["access"][self.KEY]["read"], True)
                self.assertIsNone(body["access"][self.KEY]["history"], "can't say is never a pass")

    def test_hubdata_maps_every_failure_to_unavailable(self):
        """The one call path: whatever the transport raises, LiveHub raises HubUnavailable (or, for history,
        NoAccess / Throttled for the hub's own refusals), never the raw error."""
        from datetime import timedelta

        from bdh_sdk import appliances as ap

        class Broken:
            def __init__(self, exc):
                self.exc = exc

            def __getattr__(self, name):
                def fail(*a, **k):
                    raise self.exc
                return fail

        for exc in (RuntimeError("no hub"), ConnectionRefusedError(), OSError("down"), ValueError("bad json"),
                    TypeError("bad reply"), KeyError("appliances"), ap.HubError("x", code="unknown_op"),
                    ap.HubError("x", code="unavailable")):
            with self.subTest(exc=repr(exc)), mock.patch.object(ap, "client", Broken(exc)):
                live = hubdata.LiveHub()
                with self.assertRaises(hubdata.HubUnavailable):
                    live.view(ADMIN)
                with self.assertRaises(hubdata.HubUnavailable):
                    live.series("hp", "outdoor_temp", live.now - timedelta(hours=1), live.now, 60)
        with mock.patch.object(ap, "client", object()):
            with self.assertRaises(hubdata.HubUnavailable, msg="an SDK without the call"):
                hubdata.LiveHub().view(ADMIN)

        class Junk:
            def state(self):
                return {"appliances": [{"no": "key"}]}

        with mock.patch.object(ap, "client", Junk()), self.assertRaises(hubdata.HubUnavailable):
            hubdata.LiveHub().view(ADMIN)