"""The home tile's status line (ux §6), per role. Never "All good" on stale or partial data."""
from bdh_sdk import ADMIN, GUEST, INFO, WARN, Status

from . import hubdata, present


def status(mode=None):
    role = ADMIN if mode == ADMIN else GUEST
    try:
        view = hubdata.for_request().view(role)
    except hubdata.HubUnavailable:
        view = None
    text, level = present.tile_line(view, role)
    fresh = view is not None and not view.get("unreachable")
    return Status(text, level=WARN if level == "warn" else INFO, refresh=60, fresh=fresh)
