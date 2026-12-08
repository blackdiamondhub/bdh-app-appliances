"""Pages. Server-rendered from the hub's appliance view; JS only enhances (tabs, charts, polling).

Role is the hub's: an admin is a signed-in hub admin (``bdh_sdk.auth.is_admin``),
everyone else is a guest. Admin-only pages are 404 for guests (not 403), so a
guest can't learn which keys exist.

Writes are M8a: until the hub has the app's action ops and tickets, every write
answers 501 with plain words and the hub's own page stays the place to change things.
"""
import json
import logging

from bdh_sdk import ADMIN, GUEST
from bdh_sdk import units as hub_units
from bdh_sdk.auth import is_admin
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import charts, hubdata, present

log = logging.getLogger(__name__)

NOT_YET = ("Changes from this app need a hub update that isn't installed yet. "
           "Use Appliances on the hub's menu for now.")
#: History refused (ux §3.15): one line in the empty-line style. The page's live denial (app.js denyHistory)
#: clones the same rendered partial (``_nohistory.html``), so the two can't drift apart.
NO_HISTORY = {GUEST: "History isn't available here.", ADMIN: "This app can't read history."}
NO_HISTORY_LINK = "Allow it in Settings → Apps → Appliances ›"
APP_ID = "home_appliances"
#: The empty Recent changes line. "No changes" is a claim about the hub, so it shows only when a reachable hub
#: answered with no rows; a cached (unreachable) view says it couldn't ask. app.js swaps the same two texts live
#: (NO_CHANGES / CANT); a test pins them together.
NO_CHANGES = "No changes from the hub yet."
CANT_LOAD = "Couldn't load just now."


def no_history(role):
    """``{"text", "link"}`` for the refused-history line: admins get the way to allow it."""
    return {"text": NO_HISTORY[role],
            "link": present.nav("hub_settings_app", NO_HISTORY_LINK, (APP_ID,)) if role == ADMIN else None}


def _role(request):
    return ADMIN if is_admin(request) else GUEST


def _base(request, view, role):
    tz = present.tzinfo(view) if view else None
    night = bool(view) and present.is_night(view["now"], tz)
    unreachable = bool(view and view.get("unreachable"))
    return {"role": role, "is_admin": role == ADMIN, "night": night, "rev": (view or {}).get("rev", ""),
            "unreachable": unreachable, "no_changes": CANT_LOAD if unreachable else NO_CHANGES}


def _view(request, role):
    hub = hubdata.for_request(request)
    try:
        return hub, hub.view(role)
    except hubdata.HubUnavailable as exc:
        log.warning("Appliance view unavailable: %s", exc)
        return hub, None


def _appliance(view, key):
    a = present.find(view, key) if view else None
    if a is None:
        raise Http404("No such appliance")
    return a


def _phone(request):
    return request.GET.get("phone") == "1"


def _down(request, view, role, back=True):
    """The hub couldn't answer (no view at all): one centred "Can't reach the hub" state, 200, never a 500 or
    404. Every page but the overview keeps the generic way back (never the appliance's own name or key)."""
    ctx = _base(request, view, role)
    ctx.update(down=True, ov=None, back=back)
    return render(request, "home_appliances/overview.html", ctx)


@require_GET
def index(request):
    role = _role(request)
    hub, view = _view(request, role)
    if view is None:
        return _down(request, view, role, back=False)
    ctx = _base(request, view, role)
    ov = present.overview(view, role)
    for c in ov["cards"]:
        if c.get("spark"):
            a = present.find(view, c["key"])
            try:
                c["spark_path"] = charts.sparkline(hub, a, view, c["spark"])
            except hubdata.HubUnavailable:
                c["spark_path"] = None
    ctx.update(down=False, ov=ov)
    return render(request, "home_appliances/overview.html", ctx)


@require_GET
def detail(request, key):
    role = _role(request)
    _hub, view = _view(request, role)
    if view is None:
        return _down(request, view, role)
    a = _appliance(view, key)
    d = present.detail(a, view, role)
    range_key = request.GET.get("range", "24h")
    if range_key not in charts.RANGES:
        range_key = "24h"
    # Charts are drawn by api/chart at the page's real width once History is on screen, so a page load
    # spends the hub's history budget once (not once here and again for the real width).
    rendered = [{"id": ch["id"], "title": ch["title"]} for ch in d["charts"]]
    ctx = _base(request, view, role)
    tab = request.GET.get("tab", "now")
    if tab not in ("now", "history", "changes") or (tab == "changes" and role != ADMIN):
        tab = "now"
    ctx.update(d=d, a=a, charts=rendered, range=range_key, tab=tab, history_denied=a.get("history_access") is False,
               no_history=no_history(role),
               ranges=[{"key": k, "title": t, "sel": k == range_key} for k, t, _s, _st in present.ranges()])
    return render(request, "home_appliances/detail.html", ctx)


@require_GET
def changes(request, key):
    role = _role(request)
    if role != ADMIN:
        raise Http404("Admins only")
    _hub, view = _view(request, role)
    if view is None:
        return _down(request, view, role)
    a = _appliance(view, key)
    tz = present.tzinfo(view)
    try:
        pages = max(1, min(int(request.GET.get("pages", "1")), 20))
    except ValueError:
        pages = 1
    rows = present.change_rows(a, view, tz)
    ctx = _base(request, view, role)
    ctx.update(a=a, card=present.card(a, view, hub_units.units(view.get("units")), tz, role),
               rows=rows[:50 * pages], more=len(rows) > 50 * pages, next_pages=pages + 1)
    return render(request, "home_appliances/changes.html", ctx)


@require_http_methods(["GET", "POST"])
def details(request, key):
    role = _role(request)
    if role != ADMIN:
        raise Http404("Admins only")
    _hub, view = _view(request, role)
    if view is None:
        return _down(request, view, role)
    a = _appliance(view, key)
    ctx = _base(request, view, role)
    tz = present.tzinfo(view)
    ctx.update(a=a, card=present.card(a, view, hub_units.units(view.get("units")), tz, role),
               fields=present.identity_fields(a), error=NOT_YET if request.method == "POST" else "")
    return render(request, "home_appliances/details.html", ctx)


def _geometry(request, width):
    """The plot edges the page's drawn charts use (``x0``, ``x1``), so one redrawn chart lines up with them."""
    try:
        x0, x1 = float(request.GET["x0"]), float(request.GET["x1"])
    except (KeyError, ValueError):
        return None
    return {"x0": x0, "x1": x1} if 0 <= x0 < x1 <= width else None


@require_GET
def chart(request, key):
    """Every chart at the page's real width, on one shared plot width (JSON, so the page swaps them in place):
    ``{"charts": [{"id", "svg", "points", "empty", "retry", "note"}]}``. With ``id`` only that chart is drawn
    (the page's "Try again"), on the ``x0``/``x1`` edges given, and its fields are at the top level too.

    403 ``{"state": "no_access"}`` when the hub refuses this appliance's history: the page drops every chart."""
    role = _role(request)
    hub, view = _view(request, role)
    if view is None:
        return JsonResponse({"error": "Can't reach the hub right now."}, status=503)
    a = _appliance(view, key)
    d = present.detail(a, view, role)
    chart_id = request.GET.get("id", "")
    if not d["charts"] or (chart_id and chart_id not in {c["id"] for c in d["charts"]}):
        raise Http404("No such chart")
    range_key = request.GET.get("range", "24h")
    if range_key not in charts.RANGES:
        return JsonResponse({"error": "Unknown range."}, status=400)
    try:
        width = max(280, min(int(request.GET.get("w", "820")), 1920))
    except ValueError:
        width = 820
    if a.get("history_access") is False:
        return JsonResponse({"state": "no_access", "error": NO_HISTORY[role]}, status=403)
    try:
        if chart_id:
            outs = [charts.render_one(hub, a, view, chart_id, range_key, width, _phone(request),
                                      _geometry(request, width))]
        else:
            outs = charts.render_all(hub, a, view, range_key, width, phone=_phone(request))
    except hubdata.NoAccess:
        return JsonResponse({"state": "no_access", "error": NO_HISTORY[role]}, status=403)
    except hubdata.HubUnavailable:
        return JsonResponse({"error": "Can't reach the hub right now."}, status=503)
    items = [{"id": o["id"], "svg": o["svg"], "points": o["points"], "empty": o["empty"], "retry": o.get("retry", False),
              "note": o["note"] or (f"{o['band_title']} below" if o["band_title"] else "")} for o in outs]
    body = {"charts": items}
    if chart_id:
        body.update(next(i for i in items if i["id"] == chart_id))
    return JsonResponse(body)


#: The most appliance keys one guard poll answers. Keys past it are answered ``None`` ("not verified"), which
#: the page treats like every unverified key: cleared once its last check is older than the deadline. Never a
#: silent pass.
MAX_GUARD_KEYS = 200


def _keys(request, name):
    raw = request.GET.get(name, "")
    return list(dict.fromkeys(k for k in raw.split(",") if k))


@require_GET
def rev(request):
    """The page guard's poll (app.js ``guard``; ux §3.1, reviews round 2 and 3): the view's revision, the
    visitor's role now, and the access of everything the page has on screen, so a denial drops that data at
    once (never deferred, even mid-interaction):

    - ``role``: the hub's role for this visitor now. A page with admin data drops it all when it reads
      ``guest`` (signed out).
    - ``keys=a,b``: ``access[key].read`` is False once that appliance left this visitor's view.
    - ``h=a,b``: ``access[key].history``, False once the hub refuses that appliance's history.

    An access check never spends the data budget: history access comes from the view's own per-appliance flag
    (one view call answers every key; :func:`hubdata.history_access`). Only the interim SDK 0.66 path, which
    has no flag, probes, and it probes in the order the page asks (oldest-verified first), stopping when the
    budget is spent. Anything not checked is ``None``, which the page never counts as a pass. While the hub is
    unreachable (a cached view), reads are answered from the cache but history is ``None``: the charts expire.
    """
    role = _role(request)
    hub, view = _view(request, role)
    if view is None:
        return JsonResponse({"rev": None, "unreachable": True, "role": role})
    body = {"rev": view.get("rev"), "unreachable": bool(view.get("unreachable")), "role": role, "access": {}}
    for i, key in enumerate(_keys(request, "keys")):
        body["access"].setdefault(key, {})["read"] = (present.find(view, key) is not None) if i < MAX_GUARD_KEYS else None
    probing = True
    for i, key in enumerate(_keys(request, "h")):
        entry = body["access"].setdefault(key, {})
        if i >= MAX_GUARD_KEYS:
            entry.setdefault("history", None)
            continue
        a = present.find(view, key)
        if a is None:
            entry.update(read=False, history=False)
            continue
        if view.get("unreachable"):
            entry["history"] = None  # a cached view can't vouch for history: it expires at the page's deadline
            continue
        flag = hubdata.history_access(a)
        if flag is None and probing:
            flag = hub.can_history(a)
            probing = flag is not None  # the budget ran out: the rest wait for the next poll
        entry["history"] = flag
    return JsonResponse(body)


@require_POST
def action(request):
    """Every write (Set, Acknowledge, Keep, Set back, Save details, lights): M8a. Plain words, no change."""
    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "That request wasn't readable."}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"error": "That request wasn't readable."}, status=400)
    return JsonResponse({"error": NOT_YET, "state": "not_yet"}, status=501)
