"""Where the app's appliance data comes from.

Pages call :func:`for_request` and get an object with the ``view`` shape of
plan §2.2 (``{rev, units, tz, now, appliances, hub_incidents, found}``), the
chart series and the write actions. Two sources:

- :class:`LiveHub` reads the hub through ``bdh_sdk.appliances.client`` as
  SDK 0.66 offers it (``state`` and ``history``). It maps that onto the
  ``view`` shape with what 0.66 carries; the hub's own ``view`` op (M8a-1,
  SDK 0.67) replaces the mapping.
- :class:`FixtureHub` serves ``tests/fixtures/view/<name>.json``: the states
  PR2's ``state`` can't express yet (No connector, Being removed, found,
  guides, overrides, each disabled reason). Tests and the screenshot server
  use it; production never does (only ``settings.BDH_APPLIANCES_FIXTURE`` or a
  test harness selects it).

Role is always the hub's: ``admin`` or ``guest`` from the signed identity.
A guest gets the guest-safe projection (plan §2.2): shared, normal-sensitivity
appliances only, history included; never the hub's headline, incident text,
identity, changes or overrides, and never a control of a water heater (the
hub's hard rule: guests may see a shared heater but not change it).

History reads go through :class:`HistoryBudget`, the app-side mirror of the
hub's ``appliances.history`` bucket, so a page paces itself inside it. A
refused read is :class:`NoAccess` (the grant or sharing is gone: the page
drops what it shows) or :class:`Throttled` (only that chart goes blank, with
"Try again").
"""
import hashlib
import json
import math
import random
import threading
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import labels

FIXTURE_DIR = Path(__file__).parent / "tests" / "fixtures" / "view"
ADMIN, GUEST = "admin", "guest"
#: Contracts guests never control, whatever the sharing switch says (the hub's ``GUEST_CONTROL_FORBIDDEN``).
#: Guests still *see* a shared heater (overview, detail, History); they get no control markup.
GUEST_CONTROL_FORBIDDEN = frozenset({"water_heater/1"})
#: How long a reading counts as fresh when the hub doesn't say (LiveHub only).
FRESH_S = 15 * 60


class HubUnavailable(Exception):
    """The hub didn't answer; pages keep the last values with "Can't reach the hub right now"."""


class NotYet(Exception):
    """The hub this app talks to can't do this yet (it needs M8a)."""


class NoAccess(Exception):
    """The hub refused: the app's grant or the guest sharing for this appliance is gone. Never retried."""


class Throttled(Exception):
    """Over the hub's history budget right now; only the chart that asked goes blank (with "Try again")."""


#: Hub error codes that mean "not for you" (the hub answers ``not_found`` for an appliance it hides).
DENIED_CODES = frozenset({"forbidden", "not_found", "no_access", "bad_ticket"})


class HistoryBudget:
    """The hub's ``appliances.history`` bucket for this app (PR2 ``broker/ratelimit.py``: 1/s, burst 5),
    mirrored here so the app spends it in order instead of being refused.

    :meth:`take` books a token, waiting up to ``max_wait`` seconds for one; past that it raises
    :class:`Throttled` at once (no queue builds up behind a slow page). Booking happens under the lock
    and the wait outside it, so callers in other threads see the debt and wait their turn.
    """

    RATE, BURST, MAX_WAIT = 1.0, 5.0, 1.5

    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep = clock, sleep
        self.tokens, self.last = self.BURST, None
        self._lock = threading.Lock()

    def take(self, max_wait=None):
        max_wait = self.MAX_WAIT if max_wait is None else max_wait
        with self._lock:
            now = self.clock()
            if self.last is not None:
                self.tokens = min(self.BURST, self.tokens + (now - self.last) * self.RATE)
            self.last = now
            wait = max(0.0, (1 - self.tokens) / self.RATE)
            if wait > max_wait + 1e-9:
                raise Throttled("history budget")
            self.tokens -= 1
        if wait > 0:
            self.sleep(wait)


#: One per process: the hub keeps one bucket per app.
BUDGET = HistoryBudget()


# -- time ----------------------------------------------------------------------------------------

def _parse_time(value, now):
    """A fixture time: ISO 8601, or an offset from ``now`` ("-3m", "-2h", "-5d", "+40m")."""
    if value is None or isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, dt_timezone.utc)
    text = str(value)
    if text[:1] in "+-" and text[-1:] in "smhd":
        n = float(text[:-1])
        unit = {"s": 1, "m": 60, "h": 3600, "d": 86400}[text[-1]]
        return now + timedelta(seconds=n * unit)
    out = datetime.fromisoformat(text)
    return out if out.tzinfo else out.replace(tzinfo=dt_timezone.utc)


def _rng(*parts):
    seed = int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)
    return random.Random(seed)


# -- the guest-safe projection (plan §2.2) -------------------------------------------------------------

def guest_controls_forbidden(a):
    """Whether guests may never control ``a`` (its type, or the base contract it extends)."""
    return bool({a.get("type"), a.get("extends")} & GUEST_CONTROL_FORBIDDEN)


def guest_projection(view):
    out = {k: view[k] for k in ("rev", "units", "tz", "now", "unreachable") if k in view}
    out.update(role=GUEST, found=[], hub_incidents=[], appliances=[])
    for a in view["appliances"]:
        if not a.get("guest_shared") or a.get("sensitivity", "normal") != "normal":
            continue
        if a.get("removing") or (a.get("connector") or {}).get("state") not in ("bound", "stopped"):
            continue
        counts = {}
        for i in a.get("incidents") or ():
            counts[i["severity"]] = counts.get(i["severity"], 0) + 1
        controls = {} if guest_controls_forbidden(a) else {
            n: {k: v for k, v in c.items() if k not in ("cap_text", "force", "next_allowed_at")}
            for n, c in (a.get("controls") or {}).items() if c.get("guest")}
        vendor = a.get("vendor") if (a.get("vendor") or {}).get("guest") else None
        out["appliances"].append({
            "key": a["key"], "type": a["type"], "extends": a.get("extends"), "name": a["name"], "verdict": a["verdict"],
            "guest_headline": labels.GUEST_HEADLINES.get(a["verdict"], "Working normally."),
            "values": a.get("values") or {}, "controls": controls, "incident_counts": counts,
            "connector": {"state": (a.get("connector") or {}).get("state")}, "source": a.get("source"),
            "vendor": vendor, "history": a.get("history") or {}, "guest_shared": True,
            "history_access": a.get("history_access", True),
        })
    return out


def history_access(a):
    """The view's own answer to "may this visitor see ``a``'s history now": True or False from the projection
    (M8a-1 ``appliances.view`` sends it per appliance), or None when the view has no flag (SDK 0.66's
    ``state``), so the caller must ask by other means. Never spends the history budget."""
    flag = a.get("history_access")
    return flag if isinstance(flag, bool) else None


#: The interim probe's bucket for fixture runs (tests, the shot server): the same shape as the hub's.
FIXTURE_BUDGET = HistoryBudget()


# -- fixtures ------------------------------------------------------------------------------------------

def fixture_names():
    return sorted(p.stem for p in FIXTURE_DIR.glob("*.json"))


class FixtureHub:
    """A ``view`` from a fixture file, with deterministic history (tests and screenshots only)."""

    def __init__(self, name, now=None, deny_history=(), throttle=(), interim=False, budget=None):
        self.name = name
        #: Act like the SDK 0.66 path: no access flag in the view, so the guard probes history inside the
        #: budget (tests and the round-3 browser regression).
        self.interim = bool(interim)
        self.budget = budget or FIXTURE_BUDGET
        #: Sensors the "hub" answers ``rate_limited`` for (the chart's "Try again" state; tests and shots).
        self.throttle = frozenset(throttle or ())
        #: Keys whose history the hub refuses (the history grant or the sharing was revoked; tests and shots).
        self.deny_history = frozenset(deny_history or ())
        raw = json.loads((FIXTURE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        if raw.get("base"):
            base = json.loads((FIXTURE_DIR / f"{raw['base']}.json").read_text(encoding="utf-8"))
            base.update({k: v for k, v in raw.items() if k != "base"})
            raw = base
        self.raw = raw
        tz = ZoneInfo(raw.get("tz", "America/Vancouver"))
        if now is None:
            now = datetime.fromisoformat(raw.get("now", "2026-12-08T10:27:00"))
        self.now = now if now.tzinfo else now.replace(tzinfo=tz)
        self.tz = tz

    # The whole view, in the requested role.
    def view(self, role=ADMIN):
        if self.raw.get("unreachable_without_values"):
            raise HubUnavailable("fixture: the hub is down")
        t = lambda v: _parse_time(v, self.now)  # noqa: E731
        apps = []
        for a in self.raw.get("appliances", ()):
            a = json.loads(json.dumps(a))  # a deep copy
            a.setdefault("verdict", "good")
            a.setdefault("headline", "Working normally.")
            a.setdefault("connector", {"state": "bound"})
            a.setdefault("sensitivity", "normal")
            a["values"] = {s: {"value": v[0], "at": t(v[1])} for s, v in (a.get("values") or {}).items()}
            for key in ("verdict_at",):
                a[key] = t(a.get(key))
            c = a["connector"]
            c["since"] = t(c.get("since"))
            for i in a.get("incidents") or ():
                for k in ("opened_at", "acknowledged_at", "hidden_at", "due_since"):
                    i[k] = t(i.get(k))
            for row in a.get("changes") or ():
                row["at"] = t(row["at"])
            for row in a.get("recent_events") or ():
                row["at"] = t(row["at"])
            if a.get("override"):
                a["override"]["since"] = t(a["override"]["since"])
            for ctl in (a.get("controls") or {}).values():
                if ctl.get("next_allowed_at"):
                    ctl["next_allowed_at"] = t(ctl["next_allowed_at"])
            if self.interim:
                a.pop("history_access", None)  # 0.66's state has no access flag
            else:  # the view projection's per-appliance flag (M8a-1)
                a["history_access"] = a["key"] not in self.deny_history and a.get("history_access", True) is not False
            apps.append(a)
        hub_incidents = json.loads(json.dumps(self.raw.get("hub_incidents", [])))
        for i in hub_incidents:
            i["opened_at"] = t(i.get("opened_at"))
            i["acknowledged_at"] = t(i.get("acknowledged_at"))
        view = {"rev": self.raw.get("rev", 1), "units": self.raw.get("units", "metric"),
                "tz": str(self.tz), "now": self.now, "role": ADMIN, "appliances": apps,
                "hub_incidents": hub_incidents, "found": self.raw.get("found", []),
                "unreachable": bool(self.raw.get("unreachable"))}
        return guest_projection(view) if role == GUEST else view

    # -- history ------------------------------------------------------------------------------------
    def _appliance(self, key):
        if key in self.deny_history:
            raise NoAccess(key)
        for a in self.raw.get("appliances", ()):
            if a["key"] == key:
                return a
        raise KeyError(key)

    def can_history(self, a):
        """The interim probe (as :meth:`LiveHub.can_history`): one budget token, then True or False; None when
        the budget is spent. Only reached when the view has no access flag."""
        try:
            self.budget.take(0)
        except Throttled:
            return None
        return a["key"] not in self.deny_history

    def _gaps(self, a):
        return [(_parse_time(g[0], self.now), _parse_time(g[1], self.now)) for g in (a.get("history") or {}).get("gaps", ())]

    def series(self, key, sensor, since, until, step):
        """``[[epoch, value|None], ...]`` every ``step`` seconds; ``None`` inside the fixture's gaps."""
        a = self._appliance(key)
        if sensor in self.throttle:
            raise Throttled(sensor)
        current = (a.get("values") or {}).get(sensor)
        if current is None or not isinstance(current[0], (int, float)) or isinstance(current[0], bool):
            return []
        end_value = float(current[0])
        spec = (a.get("history") or {}).get("series", {}).get(sensor, {})
        amp = spec.get("amp", max(abs(end_value) * 0.12, 1.5))
        lo, hi = spec.get("min"), spec.get("max")
        if lo is None and labels.SENSOR_KIND.get(sensor) != "temp" and end_value >= 0:
            lo = 0.0  # only temperatures go below zero; idle power or heat out must not wander negative
        gaps = self._gaps(a)
        rng = _rng(self.name, key, sensor)
        start = math.floor(since.timestamp() / step) * step
        n = int((until.timestamp() - start) // step) + 1
        # A random walk that ends on the current value (so the card and chart agree).
        walk = [0.0]
        for _ in range(n - 1):
            walk.append(walk[-1] * 0.92 + rng.uniform(-1, 1) * amp * 0.35)
        shift = end_value - walk[-1]
        out = []
        for i in range(n):
            ts = start + i * step
            when = datetime.fromtimestamp(ts, dt_timezone.utc)
            day = math.sin(2 * math.pi * ((ts % 86400) / 86400.0)) * amp * 0.5
            v = walk[i] + shift + (day - math.sin(2 * math.pi * ((until.timestamp() % 86400) / 86400.0)) * amp * 0.5)
            if lo is not None:
                v = max(lo, v)
            if hi is not None:
                v = min(hi, v)
            if any(g0 <= when < g1 for g0, g1 in gaps):
                out.append([ts, None])
            else:
                out.append([ts, round(v, 2)])
        return out

    def segments(self, key, sensor, since, until):
        """State changes as ``[[t0, t1, value|None], ...]`` (plan §2.2 ``shape:"changes"``)."""
        a = self._appliance(key)
        spec = (a.get("history") or {}).get("bands", {}).get(sensor)
        if not spec:
            cur = (a.get("values") or {}).get(sensor)
            if cur is None:
                return []
            spec = [["-31d", cur[0]]]
        points = [(_parse_time(p[0], self.now), p[1]) for p in spec]
        cuts = []
        for g0, g1 in self._gaps(a):
            cuts.append((g0, g1))
        out = []
        for i, (t0, value) in enumerate(points):
            t1 = points[i + 1][0] if i + 1 < len(points) else until
            t0, t1 = max(t0, since), min(t1, until)
            if t1 <= t0:
                continue
            out.append([t0, t1, value])
        # Gaps cut through bands too.
        for g0, g1 in cuts:
            cut = []
            for t0, t1, v in out:
                if t1 <= g0 or t0 >= g1:
                    cut.append([t0, t1, v])
                    continue
                if t0 < g0:
                    cut.append([t0, g0, v])
                cut.append([max(t0, g0), min(t1, g1), None])
                if t1 > g1:
                    cut.append([g1, t1, v])
            out = cut
        if out and out[0][0] > since:
            out.insert(0, [since, out[0][0], None])
        return [[s[0].timestamp(), s[1].timestamp(), s[2]] for s in out]

    def feeds(self, key, since, until):
        """``[[epoch, portions|None], ...]``: two feeds a day at 7:30 and 17:30 hub time, none in gaps."""
        a = self._appliance(key)
        gaps = self._gaps(a)
        spec = (a.get("history") or {}).get("feeds", {"times": ["07:30", "17:30"], "portions": 2})
        out = []
        day = since.astimezone(self.tz).date()
        while day <= until.astimezone(self.tz).date():
            for hm in spec["times"]:
                h, m = map(int, hm.split(":"))
                when = datetime(day.year, day.month, day.day, h, m, tzinfo=self.tz)
                if since <= when <= min(until, self.now) and not any(g0 <= when < g1 for g0, g1 in gaps):
                    out.append([when.timestamp(), spec["portions"]])
            day += timedelta(days=1)
        return out

    # -- admin writes: not in M8b-1 ----------------------------------------------------------------
    def action(self, op, **kwargs):
        raise NotYet(op)


class LiveHub:
    """The hub through SDK 0.66's ``state`` and ``history`` (interim; ``view`` replaces it in 0.67)."""

    def __init__(self, now=None, budget=None):
        from django.utils import timezone

        self.now = now or timezone.now()
        self.budget = budget or BUDGET

    def _call(self, op, *args, **kwargs):
        """Every hub call goes through here, so no page can 500 on a hub that can't answer.

        A history refusal is :class:`NoAccess` / :class:`Throttled`. Anything else is :class:`HubUnavailable`
        (the page's "Can't reach the hub" / "Couldn't load just now"): a hub without the op (``unknown_op``),
        the broker refusing the connection, no broker at all (the SDK's in-process backend raises
        ``RuntimeError``, e.g. under ``hub_smoke``), an SDK without the client. ``AssertionError`` passes
        through: that is a test fake failing the test, never the hub (the SDK's own rule)."""
        try:
            from bdh_sdk import appliances as ap

            fn = getattr(ap.client, op)
        except Exception as exc:  # noqa: BLE001 - an SDK without the consumer client
            raise HubUnavailable(f"appliances.{op}: no client ({exc})") from None
        try:
            return fn(*args, **kwargs)
        except AssertionError:
            raise
        except Exception as exc:  # noqa: BLE001 - see the docstring: every failure degrades
            code = getattr(exc, "code", None) or type(exc).__name__
            if op == "history":
                if code == "rate_limited":
                    raise Throttled(str(exc)) from None
                if code in DENIED_CODES:
                    raise NoAccess(str(exc)) from None
            raise HubUnavailable(f"appliances.{op}: {code}: {exc}") from None

    def _history(self, key, sensor, since, until, step=None, max_wait=None):
        """One ``appliances.history`` call inside the budget; refusals mapped to NoAccess / Throttled."""
        self.budget.take(max_wait)
        return self._call("history", key, sensor, since, until, step=step)

    def can_history(self, a):
        """A one-minute read of a sensor ``a`` reports: False if the hub refuses, None if it can't say now.

        Spends one history token, only when the page has history on screen (the rev poll asks)."""
        sensor = next((s for s in (a.get("values") or {}) if s != "online"), None)
        if sensor is None:
            return None
        until = self.now.timestamp()
        try:
            self._history(a["key"], sensor, until - 60, until, max_wait=0)
        except NoAccess:
            return False
        except (Throttled, HubUnavailable):
            return None
        return True

    def view(self, role=ADMIN):
        from bdh_sdk import units as hub_units

        try:
            from django.conf import settings

            tz = str(getattr(settings, "TIME_ZONE", "UTC") or "UTC")
        except Exception:  # noqa: BLE001 - outside Django (scripts)
            tz = "UTC"
        if role == GUEST:
            # 0.66's state says nothing about guest sharing, so a guest sees nothing until the
            # hub's view op (M8a-1) projects it. Never guess sharing app-side.
            return {"rev": 0, "units": hub_units.system(), "tz": tz, "now": self.now, "role": GUEST,
                    "appliances": [], "hub_incidents": [], "found": [], "unreachable": False}
        answer = self._call("state")
        try:
            return self._map_state(answer, tz)
        except AssertionError:
            raise
        except Exception as exc:  # noqa: BLE001 - a reply this app can't read is "couldn't load", never a 500
            raise HubUnavailable(f"appliances.state: unreadable reply ({type(exc).__name__}: {exc})") from None

    def _map_state(self, answer, tz):
        from bdh_sdk import units as hub_units

        apps = []
        for item in answer.get("appliances", ()):
            observed = item.get("observed_at")
            at = datetime.fromtimestamp(observed, dt_timezone.utc) if observed else None
            values = {s: {"value": v, "at": at} for s, v in (item.get("values") or {}).items()}
            fresh = at is not None and (self.now - at).total_seconds() < FRESH_S
            online = (values.get("online") or {}).get("value")
            verdict = "good" if fresh and online else "unknown"
            apps.append({
                "key": item["key"], "type": item.get("type") or "", "extends": item.get("extends"),
                "name": item.get("name") or "",
                "verdict": verdict, "headline": "Working normally." if verdict == "good" else "",
                "values": values, "connector": {"state": "bound"}, "controls": {}, "incidents": [],
                "sensitivity": "normal", "guest_shared": False, "history": {},
                # An extension contract's own readings: the connector's label/unit (the view op projects them).
                "sensor_defs": item.get("sensor_defs") or {},
            })
        rev = hashlib.sha256(json.dumps(answer, sort_keys=True, default=str).encode()).hexdigest()[:12]
        return {"rev": rev, "units": hub_units.system(), "tz": tz, "now": self.now, "role": ADMIN,
                "appliances": apps, "hub_incidents": [], "found": [], "unreachable": False}

    def series(self, key, sensor, since, until, step):
        answer = self._history(key, sensor, since.timestamp(), until.timestamp(), step=step)
        points = answer.get("points") or []
        out, prev = [], None
        for t, v in points:
            if prev is not None and t - prev > 3 * step:
                out.append([prev + step, None])
            out.append([t, v])
            prev = t
        return out

    def segments(self, key, sensor, since, until):
        answer = self._history(key, sensor, since.timestamp(), until.timestamp())
        return segments_from_points(answer.get("points") or [], since.timestamp(), until.timestamp(), FRESH_S)

    def feeds(self, key, since, until):
        fed = self._history(key, "last_fed_at", since.timestamp(), until.timestamp()).get("points") or []
        portions = self._history(key, "last_fed_portions", since.timestamp(), until.timestamp()).get("points") or []
        return pair_feeds(fed, portions)

    def action(self, op, **kwargs):
        raise NotYet(op)


def segments_from_points(points, since, until, fresh_s):
    """Unbucketed ``[[t, value], ...]`` to ``[[t0, t1, value|None], ...]`` (plan §2.2 rules, app side)."""
    out = []
    points = sorted(points)
    if not points:
        return [[since, until, None]]
    if points[0][0] > since:
        out.append([since, points[0][0], None])
    for i, (t, v) in enumerate(points):
        nxt = points[i + 1][0] if i + 1 < len(points) else until
        end = min(nxt, t + fresh_s, until)
        start = max(t, since)
        if end > start:
            if out and out[-1][2] == v and out[-1][1] == start:
                out[-1][1] = end
            else:
                out.append([start, end, v])
        if end < nxt and nxt <= until:
            out.append([end, nxt, None])
    if out and out[-1][1] < until:
        out.append([out[-1][1], until, None])
    return out


def pair_feeds(fed, portions):
    """Each change of ``last_fed_at`` is one feed; portions from the same report or the next within 60 s."""
    out, seen = [], set()
    for at, fed_at in sorted(fed):
        if fed_at is None:
            continue
        key = int(fed_at)
        if key in seen:
            continue
        seen.add(key)
        p = next((v for t, v in portions if 0 <= t - at <= 60), None)
        out.append([fed_at, p])
    return out


def for_request(request=None):
    """The data source for this request: a fixture only when a test or the shot server set one."""
    name = getattr(request, "bdh_fixture", None) if request is not None else None
    now = getattr(request, "bdh_now", None) if request is not None else None
    deny = getattr(request, "bdh_deny_history", ()) if request is not None else ()
    throttle = getattr(request, "bdh_throttle", ()) if request is not None else ()
    if not name:
        try:
            from django.conf import settings

            name = getattr(settings, "BDH_APPLIANCES_FIXTURE", None)
        except Exception:  # noqa: BLE001
            name = None
    if name:
        return FixtureHub(name, now=now, deny_history=deny, throttle=throttle,
                          interim=bool(getattr(request, "bdh_interim", False)))
    return LiveHub(now=now)
