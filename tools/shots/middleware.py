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
        response = self.get_response(request)
        for name, value in picked.items():
            response.set_cookie(f"shot_{name}", value)
        return response
