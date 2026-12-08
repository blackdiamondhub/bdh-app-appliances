from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Vancouver")
ADMIN = SimpleNamespace(is_authenticated=True, is_active=True, is_staff=True, username="admin", pk=1, id=1)
GUEST = SimpleNamespace(is_authenticated=False, is_active=False, is_staff=False, username="", pk=None, id=None)
CLOCKS = {"day": datetime(2026, 12, 8, 10, 27, tzinfo=TZ), "night": datetime(2026, 12, 8, 20, 10, tzinfo=TZ)}


class ShotMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        picked = {}
        for name, default in (("fx", "sp_like"), ("as", "admin"), ("clock", "day")):
            picked[name] = request.GET.get(name) or request.COOKIES.get(f"shot_{name}") or default
        request.user = ADMIN if picked["as"] == "admin" else GUEST
        request.bdh_fixture = picked["fx"]
        request.bdh_now = CLOCKS.get(picked["clock"], CLOCKS["day"])
        # Keys whose history the "hub" refuses: ``?deny=`` for one page, or a ``shot_deny`` cookie a browser
        # check sets mid-page (revocation while the visitor is interacting). Never written back as a cookie,
        # so it can't leak into the next shot.
        deny = request.GET.get("deny") or request.COOKIES.get("shot_deny") or ""
        request.bdh_deny_history = frozenset(k for k in deny.split(",") if k)
        # Sensors the "hub" refuses as over budget (the chart's "Try again" state): ``?throttle=`` or a
        # ``shot_throttle`` cookie the shot sets on its own context. Never written back.
        request.bdh_throttle = frozenset(k for k in (request.GET.get("throttle") or request.COOKIES.get("shot_throttle") or "").split(",") if k)
        # Act like the SDK 0.66 path (no access flag: the guard probes history inside the budget).
        request.bdh_interim = (request.GET.get("interim") or request.COOKIES.get("shot_interim")) == "1"
        response = self.get_response(request)
        for name, value in picked.items():
            response.set_cookie(f"shot_{name}", value)
        return response
