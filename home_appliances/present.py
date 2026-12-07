"""View-models for the pages: words, numbers in the hub's units, sorting, per-type facts.

Everything a template shows comes through here, so the rules (no sensor keys,
"—" for unknown, hub units, hub time, the hub's verdict words) live in one
place and the tests can check them over every fixture.
"""
import json
import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bdh_sdk import units as hub_units

from . import hubdata, labels

ADMIN, GUEST = "admin", "guest"
DASH = "—"
#: ``result_text`` icon names to the page's icon sprite.
RESULT_ICONS = {"check": "ok", "clock": "clock", "info": "info", "x": "xcircle", "spinner": "clock"}


# -- time and numbers ----------------------------------------------------------------------------------

def tzinfo(view):
    try:
        return ZoneInfo(view.get("tz") or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone name reads as UTC, never an error page
        return ZoneInfo("UTC")


def clock(dt, tz):
    """"9:05 AM" in hub time."""
    if dt is None:
        return DASH
    local = dt.astimezone(tz)
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def when(dt, now, tz):
    """"2:05 PM" today, "Yesterday, 2:05 PM", else "Mon, Dec 1, 9:00 AM" (as the hub's Changes say it)."""
    if dt is None:
        return DASH
    local, today = dt.astimezone(tz), now.astimezone(tz).date()
    days = (today - local.date()).days
    if days == 0:
        return clock(dt, tz)
    if days == 1:
        return f"Yesterday, {clock(dt, tz)}"
    return f"{local:%a}, {local:%b} {local.day}, {clock(dt, tz)}"


def date_words(dt, tz):
    local = dt.astimezone(tz)
    return f"{local:%b} {local.day}"


def is_night(now, tz):
    """The night theme runs 18:00-06:00 hub time (ux §8.1)."""
    hour = now.astimezone(tz).hour
    return hour >= 18 or hour < 6


def _num(value, places=0):
    if places == 0:
        return f"{round(value):,}".replace("-", "−")
    return f"{value:,.{places}f}".replace("-", "−")


def value_parts(contract, sensor, value, u, tz=None):
    """``(value text, unit text)`` for one reading, in the hub's units: ``("55", "°C")``.

    Unknown is ``("—", "")``. A string or bool reading is words, never a key.
    """
    if value is None or value == "":
        return DASH, ""
    kind = labels.SENSOR_KIND.get(sensor)
    if isinstance(value, bool):
        if sensor == "food_low":
            return ("Low" if value else "OK"), ""
        return ("On" if value else "Off"), ""
    if isinstance(value, (list, tuple)):
        return (", ".join(labels.words(v) for v in value) if value else "Clear"), ""
    if isinstance(value, str):
        if sensor in ("mode", "mode_setting"):
            return labels.MODE_WORDS.get(value, labels.words(value)), ""
        if sensor == "operation":
            return labels.OPERATION_WORDS.get(value, labels.words(value)), ""
        if sensor == "working_mode":
            return labels.WORKING_MODE_WORDS.get(value, labels.words(value)), ""
        return labels.words(value), ""
    if sensor == "setpoint" and isinstance(value, (int, float)):
        return setpoint_parts(value, u)
    if kind == "temp":
        return _num(u.t(value)), u.temp_unit
    if kind == "delta":
        return _num(value * 1.8 if u.imperial else value), ("°F" if u.imperial else "K")
    if kind == "pct":
        return _num(value), "%"
    if kind == "power":
        if abs(value) >= 1000:
            return _num(value / 1000.0, 1), " kW"
        return _num(value), " W"
    if kind == "cop":
        return _num(value, 1), ""
    if kind == "time":
        from datetime import timezone as dt_tz

        return clock(datetime.fromtimestamp(value, dt_tz.utc), tz or ZoneInfo("UTC")), ""
    if kind == "portions":
        n = round(value)
        return str(n), (" portion" if n == 1 else " portions")
    if isinstance(kind, str) and kind.startswith(" "):
        return _num(value), kind
    return _num(value, 1 if abs(value) < 10 and value != int(value) else 0), ""


def setpoint_parts(celsius, u):
    """A set point (°C on the wire) as the stepper shows it: whole °F, or °C to the heater's 0.5 grid.

    The one formatter for set points (facts, the stepper, overrides, changes), so a value never reads
    differently in two places, and never as a whole °C the heater wasn't set to."""
    if u.imperial:
        return str(math.floor(celsius * 9 / 5 + 32 + 0.5)), u.temp_unit
    half = math.floor(celsius * 2 + 0.5) / 2
    return (str(int(half)) if half == int(half) else f"{half:.1f}"), u.temp_unit


def setpoint_stops(lo, hi, step, u):
    """``[[celsius, text], ...]``: the grid values a stepper tap moves between, each with a different text.

    In °F two 0.5 °C grid values can print as the same whole degree (47.5 and 48 °C are both 118 °F): a tap
    onto the second would change nothing on screen, so only the one nearest its printed degree is a stop."""
    n = int(round((hi - lo) / step))
    best = {}
    for i in range(n + 1):
        c = round(lo + i * step, 6)
        v, unit = setpoint_parts(c, u)
        exact = c * 9 / 5 + 32 if u.imperial else c
        miss = abs(exact - float(v))
        if v not in best or miss < best[v][0]:
            best[v] = (miss, c, v + unit)
    return sorted([c, text] for _miss, c, text in best.values())


def snap_to_stop(value, stops):
    """The stop a reported set point stands on: the one that reads the same, nearest first. A connector's grid
    in another unit (whole °F sent as °C) never lands exactly on our floats, and a tap must move from the
    value on screen to a value that reads differently, never to a neighbour with the same text."""
    if value is None or not stops:
        return value
    return min(stops, key=lambda st: abs(st[0] - value))[0]


def value_text(contract, sensor, value, u, tz=None):
    v, unit = value_parts(contract, sensor, value, u, tz)
    return v if v == DASH else f"{v}{unit}"


def _val(a, sensor):
    return ((a.get("values") or {}).get(sensor) or {}).get("value")


def has(a, sensor):
    """Does ``a``'s connector report ``sensor`` at all? An optional sensor it doesn't report hides its own fact,
    chart line or chart; one it reports with no value yet shows "—"."""
    return sensor in (a.get("values") or {})


def contract_control(contract, name):
    """The contract's own definition of control ``name`` (``bdh_sdk.appliance_contracts``), or None."""
    try:
        from bdh_sdk import appliance_contracts as ac
    except ImportError:  # pragma: no cover - every supported SDK has it
        return None
    c = ac.BASE.get(contract)
    return c.controls.get(name) if c is not None else None


def enum_values(contract, name, ctl):
    """The values control ``name`` takes on this appliance: what the hub says it declares (``values``),
    else the contract's list. Never a fixed vendor list."""
    vals = ctl.get("values")
    if isinstance(vals, (list, tuple)):
        return [v["id"] if isinstance(v, dict) else v for v in vals]
    d = contract_control(contract, name)
    return list(d.values) if d is not None and isinstance(d.values, (list, tuple)) else []


def _connector_words(ctl):
    """``{value: (label, description)}`` the connector supplied for an enum control: per-value descriptors
    (``{"id", "label", "description"}``) and/or a ``labels`` map on the control. The connector is the
    appliance's abstraction layer, so its words win over ours."""
    out = {}
    for v in ctl.get("values") or ():
        if isinstance(v, dict) and v.get("id") is not None:
            out[v["id"]] = (v.get("label") or "", v.get("description") or "")
    for v, lbl in (ctl.get("labels") or {}).items():
        old = out.get(v, ("", ""))
        if isinstance(lbl, dict):
            out[v] = (lbl.get("label") or old[0], lbl.get("description") or old[1])
        else:
            out[v] = (lbl or old[0], old[1])
    return out


def mode_word(a, value):
    """One mode in words: the connector's label, else :data:`labels.MODE_WORDS`, else :func:`labels.words`."""
    if value is None or value == "":
        return DASH
    ctl = ((a.get("controls") or {}).get("mode")) or {}
    return _connector_words(ctl).get(value, ("", ""))[0] or labels.MODE_WORDS.get(value) or labels.words(value)


def mode_options(contract, ctl, reported):
    """The Mode segment's buttons: the declared modes, known ones in :data:`labels.MODE_ORDER` first, then the
    connector's own (custom) modes in the order it declares them. Each button's words and line are the
    connector's when it supplies them; else ours for a known mode; else plain words and no line."""
    declared = enum_values(contract, "mode", ctl)
    theirs = _connector_words(ctl)
    order = [v for v in labels.MODE_ORDER if v in declared] + [v for v in declared if v not in labels.MODE_ORDER]
    hybrid = any(v in labels.HYBRID_MODES for v in order)
    out = []
    for v in order:
        lbl, desc = theirs.get(v, ("", ""))
        ours = labels.MODE_LINES.get(v, "") if (hybrid or v == "off") else ""
        out.append({"value": v, "label": lbl or labels.MODE_WORDS.get(v) or labels.words(v),
                    "line": desc or ours, "reported": v == reported})
    return out


def setpoint_grid(contract, ctl):
    """``(lo, hi, step)`` in °C for the stepper: the appliance's own grid when the hub sends one, else the
    contract's range (``min``/``max``) on a 0.5 °C step. Never one vendor's grid."""
    g = ctl.get("grid")
    if g:
        return g["lo"], g["hi"], g["step"]
    d = contract_control(contract, "setpoint")
    lo = ctl.get("min", d.min if d is not None and d.min is not None else 40)
    hi = ctl.get("max", d.max if d is not None and d.max is not None else 70)
    step = ctl.get("step") or (d.step if d is not None and d.step else 0.5)
    return lo, hi, step


def _base_type(a):
    t = a.get("type") or ""
    return t if t in labels.TYPES else (a.get("extends") or t)


# -- verdicts ------------------------------------------------------------------------------------------

def shown_verdict(a):
    """The pill's state: the hub verdict, or the connector state that replaces it."""
    if a.get("removing"):
        return "removing"
    state = (a.get("connector") or {}).get("state")
    if state == "none":
        return "no_connector"
    if state in ("not_set_up", "mapping_error"):
        return "not_set_up"
    return a.get("verdict") or "unknown"


def pill(verdict):
    return {"cls": {"no_connector": "unplug", "not_set_up": "unplug", "removing": "unplug"}.get(verdict, verdict),
            "word": labels.VERDICT_WORDS[verdict], "icon": labels.VERDICT_ICON[verdict],
            "pulse": verdict == "critical"}


def last_reading(a):
    times = [v["at"] for v in (a.get("values") or {}).values() if v.get("at")]
    return max(times) if times else None


def maintenance_due(a):
    return any(i.get("severity") == "maintenance" and i.get("state", "open") == "open"
               for i in a.get("incidents") or ())


def maintenance_headline(a):
    """``"Routine maintenance: <the connector's title>."`` from the first open maintenance item."""
    for i in a.get("incidents") or ():
        if i.get("severity") == "maintenance" and i.get("state", "open") == "open":
            what = (i.get("title") or i.get("headline") or "").strip().rstrip(".")
            if what:
                return f"Routine maintenance: {what[:1].lower()}{what[1:]}."
    return "Routine maintenance is due."


def needs_look(a):
    return shown_verdict(a) != "good"


# -- per-type facts ------------------------------------------------------------------------------------

def _fact(label, text, strong=True, warn=False):
    return {"label": label, "value": text, "strong": strong, "warn": warn}


def big_reading(a, u, tz):
    """``(big value, small words)`` for the card and Now."""
    t = _base_type(a)
    if t == "water_heater/1":
        if not has(a, "hot_water_pct") and has(a, "upper_tank_temp"):
            return value_text(t, "upper_tank_temp", _val(a, "upper_tank_temp"), u), "tank"
        pct = _val(a, "hot_water_pct")
        if pct is None:
            return DASH, "hot water"
        return f"About {int(5 * round(pct / 5.0))}%", "hot water"
    if t == "heat_pump/1":
        op = _val(a, "operation")
        word = labels.OPERATION_WORDS.get(op, labels.words(op)) if op else DASH
        out = _val(a, "outlet_temp")
        if out is None:
            out = _val(a, "supply_temp")
        return word, f"water out {value_text(t, 'outlet_temp', out, u)}" if out is not None else ""
    if t == "lights/1":
        on = _val(a, "on")
        if on is None:
            return DASH, ""
        bright = _val(a, "brightness_pct")
        small = f"{round(bright)}%" if on and bright is not None else ""
        pattern = _val(a, "pattern")
        if on and pattern:
            small = f"{small} · pattern “{pattern}”" if small else f"pattern “{pattern}”"
        return ("On" if on else "Off"), small
    if t == "pet_feeder/1":
        fed = _val(a, "last_fed_at")
        if fed is None:
            return DASH, "not fed yet"
        portions = _val(a, "last_fed_portions")
        small = "last fed"
        if portions is not None:
            n = round(portions)
            small += f" · {n} portion" + ("" if n == 1 else "s")
        return value_text(t, "last_fed_at", fed, u, tz), small
    return DASH, ""


def card_facts(a, u, tz):
    t = _base_type(a)
    if t == "water_heater/1":
        mode = _val(a, "mode_setting") or _val(a, "mode")
        out = [_fact("", mode_word(a, mode))]
        if has(a, "setpoint"):
            out.append(_fact("Set to", value_text(t, "setpoint", _val(a, "setpoint"), u)))
        return out
    if t == "heat_pump/1":
        return [_fact(lbl, value_text(t, s, _val(a, s), u))
                for lbl, s in (("Outdoor", "outdoor_temp"), ("Power", "power_w"), ("Efficiency", "cop")) if has(a, s)]
    if t == "pet_feeder/1":
        out = []
        if _val(a, "food_low"):
            out.append(_fact("", "Food low", warn=True))
        if _val(a, "feeding"):
            out.append(_fact("", "Feeding now"))
        return out
    return []


def now_facts(a, u, tz):
    """The detail's Now facts grid (ux §2.2)."""
    t = _base_type(a)
    if t == "water_heater/1":
        mode = _val(a, "mode_setting") or _val(a, "mode")
        out = [_fact("Mode", mode_word(a, mode))]
        tank_is_big = not has(a, "hot_water_pct")  # big_reading already shows the tank
        for lbl, s in (("Set to", "setpoint"), ("Tank", "upper_tank_temp"), ("Vacation", "vacation_on")):
            if has(a, s) and not (s == "upper_tank_temp" and tank_is_big):
                out.append(_fact(lbl, value_text(t, s, _val(a, s), u)))
        return out
    if t == "heat_pump/1":
        rows = [("Water out", "outlet_temp"), ("Water in", "inlet_temp"), ("Tank", "tank_temp"),
                ("Outdoor", "outdoor_temp"), ("Flow", "flow_lpm"), ("Power", "power_w"), ("Heat out", "heat_out_w"),
                ("Efficiency", "cop")]
        return [_fact(lbl, value_text(t, s, _val(a, s), u)) for lbl, s in rows if has(a, s)]
    if t == "lights/1":
        return []  # on/off and the level are the big reading; no Brightness cell under it (ux finding 15)
    if t == "pet_feeder/1":
        # Last fed and portions are the big reading; Food is the one fact that isn't (ux finding 14).
        out = []
        if has(a, "food_low"):
            out.append(_fact("Food", "Low" if _val(a, "food_low") else ("OK" if _val(a, "food_low") is False else DASH),
                             warn=bool(_val(a, "food_low"))))
        if _val(a, "feeding"):
            out.append(_fact("", "Feeding now"))
        return out
    return []


#: An extension sensor's declared unit -> how it is shown. Convertible units go through the hub's units
#: (``bdh_sdk.units``); anything else is shown with the connector's own unit.
UNIT_KIND = {"°C": "temp", "K": "delta", "%": "pct", "W": "power"}


def sensor_def(a, sensor):
    """``{"kind", "unit", "label"}`` the connector declared for ``sensor`` (the hub projects an extension
    contract's sensors as ``sensor_defs``), or ``{}`` for a base sensor."""
    return (a.get("sensor_defs") or {}).get(sensor) or {}


def _ext_parts(d, value, u):
    if value is None or value == "":
        return DASH, ""
    if isinstance(value, bool):
        return ("On" if value else "Off"), ""
    if isinstance(value, str):
        return labels.words(value), ""
    if not isinstance(value, (int, float)):
        return DASH, ""
    unit = d.get("unit") or ""
    kind = UNIT_KIND.get(unit)
    if kind == "temp":
        return _num(u.t(value)), u.temp_unit  # whole degrees, like the contract's own temperatures
    if kind == "delta":
        return _num(value * 1.8 if u.imperial else value), ("°F" if u.imperial else "K")
    if kind == "pct":
        return _num(value), "%"
    if kind == "power":
        return (_num(value / 1000.0, 1), " kW") if abs(value) >= 1000 else (_num(value), " W")
    return _num(value, 1 if abs(value) < 10 and value != int(value) else 0), (f" {unit}" if unit else "")


def reading_label(a, sensor):
    """Words for any reading ``a`` reports: ours for a base sensor; for an extension sensor the connector's
    label, else its name in words without the owner prefix (``acme_days_left`` -> "Days left")."""
    t = _base_type(a)
    d = sensor_def(a, sensor)
    if d.get("label"):
        return d["label"]
    if sensor in labels.SENSOR_KIND or any(sensor in tbl for tbl in labels.SENSOR_LABELS.values()):
        return labels.label(t, sensor)
    owner = (a.get("type") or "").split(".", 1)[0] if "." in (a.get("type") or "") else ""
    name = sensor[len(owner) + 1:] if owner and sensor.startswith(owner + "_") else sensor
    return labels.words(name)


def readings(a, u, tz, now):
    """Admin "All readings": every reported sensor in words, with its age, the connector's extension
    sensors included (its label and unit, converted to the hub's units where the unit allows)."""
    t = _base_type(a)
    out = []
    for sensor, v in sorted((a.get("values") or {}).items(), key=lambda kv: reading_label(a, kv[0])):
        if sensor == "online":
            continue
        at = v.get("at")
        age = DASH
        if at is not None:
            s = max(0, int((now - at).total_seconds()))
            age = f"{s} s" if s < 90 else (f"{s // 60} min" if s < 5400 else f"{s // 3600} h")
        d = sensor_def(a, sensor)
        if v.get("label_value"):
            val = v["label_value"]
        elif sensor in ("mode", "mode_setting"):
            val = mode_word(a, v.get("value"))
        elif d:
            p, unit = _ext_parts(d, v.get("value"), u)
            val = p if p == DASH else f"{p}{unit}"
        else:
            val = value_text(t, sensor, v.get("value"), u, tz)
        out.append({"label": v.get("label") or reading_label(a, sensor), "value": val, "age": age})
    return out


# -- links ---------------------------------------------------------------------------------------------

def nav(name, text, args=(), fragment=None):
    """A link to a hub page through the shell (``data-bdh-nav``; plan §3.3 item 10)."""
    import json

    return {"nav": name, "args": list(args), "args_json": json.dumps(list(args)), "text": text,
            "fragment": fragment}


def connectors_link(a, text):
    return nav("hub_settings_connectors", text, fragment=f"appliance-{a['key']}")


# -- the card ------------------------------------------------------------------------------------------

#: The card's 24 h sparkline: the first of these the appliance reports a value for (none: no sparkline).
SPARK_SENSORS = {"water_heater/1": ("hot_water_pct", "upper_tank_temp"),
                 "heat_pump/1": ("outlet_temp", "supply_temp", "tank_temp")}


def card(a, view, u, tz, role):
    t = _base_type(a)
    meta = labels.TYPES.get(t, {"glyph": "heatpump", "noun": "appliance", "title": "Appliance"})
    verdict = shown_verdict(a)
    last = last_reading(a)
    big_v, big_u = big_reading(a, u, tz)
    out = {
        "key": a["key"], "name": a.get("name") or meta["title"], "type": t, "glyph": meta["glyph"],
        "verdict": verdict, "pill": pill(verdict), "big_v": big_v, "big_u": big_u,
        "facts": card_facts(a, u, tz), "stale": False, "headline": "", "lines": [], "action": None, "vendor_line": None,
        "spark": None, "as_of": f"As of {clock(last, tz)}" if last else "", "as_of_clock": False, "show_values": True,
    }
    if role == GUEST:
        out["headline"] = a.get("guest_headline") or labels.GUEST_HEADLINES.get(verdict, "")
    else:
        out["headline"] = a.get("headline") or ""
    conn = a.get("connector") or {}
    if verdict == "removing":
        out.update(headline="Being removed. The hub keeps trying.", show_values=False, as_of="")
    elif verdict == "no_connector":
        out.update(headline="", show_values=False, as_of="")
        if conn.get("since"):
            out["headline"] = f"No connector since {date_words(conn['since'], tz)}."
        if role == ADMIN:
            out["lines"].append({"link": connectors_link(a, "Connect it in Settings → Connectors ›")})
    elif verdict == "not_set_up":
        out.update(show_values=bool(a.get("values")))
        if role == ADMIN:
            out["headline"] = conn.get("mapping_error") or a.get("headline") or "Its connector isn't set up yet."
            out["lines"].append({"link": connectors_link(a, "Finish it in Settings → Connectors ›")})
    elif verdict == "unknown":
        out["stale"] = True
        out["headline"] = f"Not updating · Last reading {clock(last, tz)}" if last else "Waiting for its first reading."
        out["as_of"] = f"Last reading {clock(last, tz)}" if last else ""
        if role == ADMIN and conn.get("state") == "stopped":
            out["lines"].append({"text": f"The {conn.get('title') or 'its'} connector isn't running.",
                                 "link": nav("hub_settings_apps", "Settings → Apps ›")})
    if out["show_values"] and not a.get("values"):
        out.update(big_v=DASH, big_u="", facts=[], headline=out["headline"] or "Waiting for its first reading.")
    if role == ADMIN and verdict == "good" and maintenance_due(a):
        # Routine upkeep, not a fault: the pill stays Good and the headline says what to do (ux finding 1).
        out["headline"] = maintenance_headline(a)
    if view.get("unreachable") and last and out["as_of"]:
        # Cached values while the hub can't be reached: say how old they are, with the clock glyph.
        out.update(as_of=f"Last reading {clock(last, tz)}", as_of_clock=True)
    # One action on the card: lights' Turn on/off (ux §2.2), only when the viewer may use it.
    if t == "lights/1" and verdict == "good":
        power = (a.get("controls") or {}).get("power")
        usable = control_state(a, bool(view.get("unreachable"))) == "ok"
        if power is not None and usable and (role == ADMIN or power.get("guest")):
            on = bool(_val(a, "on"))
            out["action"] = {"control": "power", "value": not on, "text": "Turn off" if on else "Turn on"}
    vendor = a.get("vendor")
    if t == "lights/1" and vendor and out["show_values"]:
        out["vendor_line"] = {"text": "Patterns and colours are in", "link": nav(vendor.get("nav", "hub_app"),
                                                                                 f"{vendor['title']} ›",
                                                                                 vendor.get("args", ()))}
    if t in ("heat_pump/1", "water_heater/1") and out["show_values"] and not out["stale"]:
        choices = SPARK_SENSORS.get(t, ())
        out["spark"] = next((s for s in choices if _val(a, s) is not None), None)
    return out


def _rank(c):
    return (labels.VERDICT_RANK.get(c["verdict"], 9), c["name"].lower())


def open_hub_incidents(view, role):
    """Hub-level incidents an admin hasn't acknowledged yet. Guests never see hub incidents."""
    if role != ADMIN or not view:
        return []
    out = [i for i in view.get("hub_incidents") or () if not i.get("acknowledged_at")]
    return sorted(out, key=lambda i: labels.VERDICT_RANK.get(_hub_verdict(i), 9))


def _hub_verdict(i):
    sev = i.get("severity", "check")
    return sev if sev in ("critical", "problem", "check") else "check"


def _says(c, role):
    """"Name: what's wrong." for one card: the admin headline when fresh, else the verdict word."""
    detail = c["headline"] if role == ADMIN and not c["stale"] else ""
    if detail:
        line = f"{c['name']}: {detail[:1].lower()}{detail[1:]}"
        return line if line.endswith(".") else line + "."
    return f"{c['name']}: {labels.VERDICT_LOWER.get(c['verdict'], 'needs a look')}."


def summary(cards, role, hub=()):
    """The banner (ux §0 rule 1): worst first, calm only when everything is calm.

    Names up to two appliances and counts the rest, so the line never names fewer
    appliances than the count says without saying so. An open hub incident (admin only)
    means it never says "Everything is working normally".
    """
    bad = [c for c in cards if c["verdict"] != "good"]
    if not cards and not hub:
        return None
    if not bad and hub:
        h = hub[0]
        title = (h.get("title") or h.get("headline") or "The hub reported a problem").rstrip(".")
        more = f" And {len(hub) - 1} more." if len(hub) > 1 else ""
        tail = (" All appliances are working normally." if len(cards) > 1 else
                " The appliance is working normally." if cards else "")
        return {"pill": pill(_hub_verdict(h)), "big": "The hub needs a look", "sub": f"{title}.{more}{tail}"}
    if not bad:
        maint = [c for c in cards if c.get("maint")]
        # One appliance and all good: the title says it all (no "It's working normally." under it).
        sub = f"{maint[0]['name']}: maintenance due." if maint and role == ADMIN else (
            "All appliances are working normally." if len(cards) > 1 else "")
        return {"pill": pill("good"), "big": "Everything is working normally", "sub": sub}
    worst = bad[0]
    n = len(bad)
    if worst["verdict"] == "critical":
        big = f"{worst['name']} needs attention now" if n == 1 else f"{n} appliances need attention now"
    else:
        big = f"{n} appliance needs a look" if n == 1 else f"{n} appliances need a look"
    if role == GUEST:
        # Guests get names only (the pills say how bad): "Cat feeder and Heat pump 2."
        names = [c["name"] for c in bad[:2]]
        line = (" and ".join(names) if n <= 2 else f"{names[0]}, {names[1]} and {n - 2} more") + "."
    else:
        line = " ".join(_says(c, role) for c in bad[:2])
        if n > 2:
            line += f" And {n - 2} more."
    if hub:
        line += " The hub needs a look too."
    elif len(cards) > n:
        line += " Everything else is working normally."
    return {"pill": pill(worst["verdict"]), "big": big, "sub": line}


def hub_incident_rows(view, tz, now):
    out = []
    for i in view.get("hub_incidents") or ():
        out.append(incident_row(i, tz, now))
    return out


def overview(view, role):
    tz, u, now = tzinfo(view), hub_units.units(view.get("units")), view["now"]
    cards = []
    for a in view.get("appliances") or ():
        c = card(a, view, u, tz, role)
        c["maint"] = maintenance_due(a)
        cards.append(c)
    cards.sort(key=_rank)
    found = []
    if role == ADMIN:
        for f in view.get("found") or ():
            n = f.get("count", 1)
            found.append({"text": f"{f['connector']} found {n} more appliance{'' if n == 1 else 's'}.",
                          "link": nav("hub_settings_connectors", f"Review {'it' if n == 1 else 'them'} in Settings → Connectors ›")})
    return {
        "role": role, "cards": cards, "summary": summary(cards, role, open_hub_incidents(view, role)),
        "found": found,
        "hub_incidents": hub_incident_rows(view, tz, now) if role == ADMIN else [],
        "empty": not cards, "unreachable": bool(view.get("unreachable")),
        "empty_link": nav("hub_settings_connectors", "Add one in Settings → Connectors ›") if role == ADMIN else None,
    }


# -- incidents -----------------------------------------------------------------------------------------

def incident_row(i, tz, now):
    sev = i.get("severity", "check")
    row = {
        "id": i.get("id"), "severity": sev, "word": labels.SEVERITY_WORDS.get(sev, "Worth a look"),
        "icon": "maint" if sev == "maintenance" else labels.VERDICT_ICON.get(sev, "check"),
        "title": i.get("title") or i.get("headline") or "", "headline": i.get("headline") or "",
        "text": i.get("text") or "", "steps": list(i.get("steps") or ()), "due": i.get("due_text") or "",
        # The hub acks a whole family only when the caller sees every child (plan §2.3), so a family with a
        # child only on the hub is never offered here, whatever "ackable" says (defence in depth).
        "guide": i.get("guide"), "ackable": bool(i.get("ackable", True)) and not i.get("acknowledged_at")
        and not i.get("hidden_count"),
        "acked": "", "hidden": [],
    }
    if i.get("acknowledged_at"):
        by = f" by {i['acknowledged_by']}" if i.get("acknowledged_by") else ""
        row["acked"] = f"Acknowledged {when(i['acknowledged_at'], now, tz)}{by}"
    for h in i.get("hidden") or ():
        row["hidden"].append(h)
    if i.get("hidden_text") or i.get("hidden_count") or i.get("hidden"):
        # Children the app can't see stay on the hub: say how many, link to hub Alerts (ux finding 16).
        n = i.get("hidden_count") or len(i.get("hidden") or ()) or 1
        since = i.get("hidden_at") or i.get("opened_at")
        row["hidden_line"] = {"since": f"Since {clock(since, tz)}" if since else "",
                              "link": nav("hub_alerts", f"{n} more alert{'' if n == 1 else 's'} about this on the hub ›")}
    guide = i.get("guide")
    if guide:
        row["guide"] = {"title": guide.get("title") or row["title"], "qr": _qr_svg(guide.get("url")),
                        "manual": nav("appliances_manual", "Manual pages ›", guide.get("args", ()))
                        if guide.get("manual", True) else None}
    return row


def _qr_svg(url):
    """An inline QR code for the phone (wall only). ``None`` without ``segno`` or a URL."""
    if not url:
        return None
    try:
        import io

        import segno
    except ImportError:
        return None
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=5, border=2, dark="#0d1420", light="#ffffff",
                                    xmldecl=False, svgns=True, title="QR code for this how-to", nl=False)
    return buf.getvalue().decode()


# -- controls ------------------------------------------------------------------------------------------

def _note(state, a, noun):
    spec = labels.CONTROL_NOTES.get(state)
    if spec is None:
        return None
    title = (a.get("connector") or {}).get("title") or "its"
    out = {"text": spec["text"].format(noun=noun, connector=title)}
    if spec.get("link"):
        out["link"] = (connectors_link(a, spec["link"]) if spec["nav"] == "hub_settings_connectors"
                       else nav(spec["nav"], spec["link"]))
    return out


def _limits(c, enabled, role, tz, what):
    """The daily-limit line of one control. At the hard cap it's one line, "Limit reached · next mode change
    at 1:27 PM", with no count above it and no Send anyway (ux finding 10, ruling Q1)."""
    if not enabled:
        return {"budget": "", "soft": False, "cap": ""}
    if c.get("cap"):
        at = c.get("next_allowed_at")
        return {"budget": "", "soft": False,
                "cap": f"Limit reached · next {what} change at {clock(at, tz)}" if at else "Limit reached for today"}
    return {"budget": c.get("budget", ""), "soft": bool(c.get("soft") and role == ADMIN), "cap": ""}


def control_state(a, unreachable=False):
    """Why controls can't be used now, or "ok". The one predicate for the Controls section and for any
    action a card offers (ux r2 finding 1: a card's Turn off showed while the hub was unreachable)."""
    state = a.get("control_state", "ok")
    if shown_verdict(a) == "unknown" and state == "ok":
        state = "stale"
    if unreachable:
        state = "hub_unreachable"
    return state


def controls(a, view, u, tz, role, unreachable=False):
    """The Controls section (M3 behaviour and words), or None. Admin: disabled with the note when it
    can't be used. Guest: only guest-shared controls, and none at all when they can't be used."""
    t = _base_type(a)
    if t not in ("water_heater/1", "lights/1"):
        return None
    if shown_verdict(a) in ("no_connector", "removing", "not_set_up"):
        return None
    meta = labels.TYPES[t]
    ctls = a.get("controls") or {}
    state = control_state(a, unreachable)
    enabled = state == "ok"
    if role == GUEST:
        if not enabled:
            return None
        ctls = {n: c for n, c in ctls.items() if c.get("guest")}
        if not ctls or t in ("water_heater/1",):
            return None
    elif not ctls:
        return None
    out = {"enabled": enabled, "note": None if enabled else _note(state, a, meta["noun"]), "rows": [],
           "override": None, "stay": a.get("stay") if enabled and role == ADMIN else "",
           "force_text": a.get("force_text", "") if role == ADMIN else "", "key": a["key"]}
    if t == "water_heater/1":
        mode = _val(a, "mode_setting") or _val(a, "mode")
        if "mode" in ctls:
            c = ctls["mode"]
            options = mode_options(t, c, mode)
            if options:
                out["rows"].append({"name": "mode", "kind": "segment", "label": "Mode", "options": options,
                                    **_limits(c, enabled, role, tz, "mode")})
        if "setpoint" in ctls:
            c = ctls["setpoint"]
            sp = _val(a, "setpoint")
            lo, hi, step = setpoint_grid(t, c)
            stops = setpoint_stops(lo, hi, step, u)
            out["rows"].append({
                "name": "setpoint", "kind": "stepper", "label": "Temperature",
                "value": snap_to_stop(sp, stops), "text": value_text(t, "setpoint", sp, u), "lo": lo, "hi": hi,
                "step": step, "imperial": u.imperial, "unit": u.temp_unit,
                "stops": json.dumps(stops, ensure_ascii=False),
                "scald": f"Scald risk above {u.temp_text(49)}", "scald_c": 49,
                **_limits(c, enabled, role, tz, "temperature"),
            })
        if "vacation" in ctls:
            out["rows"].append({"name": "vacation", "kind": "switch", "label": "Vacation",
                                "on": bool(_val(a, "vacation_on")), "budget": "", "cap": ""})
        o = a.get("override")
        if o and enabled and role == ADMIN:
            was, now_is = mode_word(a, o["intent"]), mode_word(a, o["reported"])
            if o.get("control") == "setpoint":
                was, now_is = value_text(t, "setpoint", o["intent"], u), value_text(t, "setpoint", o["reported"], u)
            out["override"] = {
                "id": o["id"], "control": o["control"], "value": o["intent"],
                "text": f"Changed at the {meta['noun']} to {now_is} at {clock(o['since'], tz)}. "
                        f"It was set to {was} from the hub.",
                "set_back": f"Set back to {was}", "keep": f"Keep {now_is}",
            }
    elif t == "lights/1":
        on = bool(_val(a, "on"))
        bright = _val(a, "brightness_pct")
        if "power" in ctls:
            out["rows"].append({"name": "power", "kind": "power", "label": "Power", "on": on,
                                "text": "Turn off" if on else "Turn on", "value": not on})
        if "brightness_pct" in ctls:
            chips = [{"value": v, "label": f"{v}%", "sel": bright is not None and round(bright) == v}
                     for v in (10, 25, 50, 75, 100)]
            between = bright is not None and not any(c["sel"] for c in chips)
            out["rows"].append({"name": "brightness_pct", "kind": "chips", "label": "Brightness", "chips": chips,
                                "between": f"At {round(bright)}%" if between else ""})
    if not out["rows"]:
        return None
    return out


# -- the detail page ------------------------------------------------------------------------------------

def about(a, view, tz, role):
    if role != ADMIN:
        return None
    ident = []
    for f in a.get("identity") or ():
        ident.append(f["value"])
    conn = a.get("connector") or {}
    out = {"identity": " · ".join(v for v in ident if v), "has_identity": bool(a.get("identity")), "lines": []}
    if conn.get("state") in ("bound", "stopped", "not_set_up", "mapping_error"):
        via = labels.SOURCE_WORDS.get(a.get("source") or "", "")
        text = f"Connected to {conn.get('title') or 'its connector'}" + (f" · via {via}" if via else "")
        out["lines"].append({"text": text, "link": connectors_link(a, "Mapping and control in Settings → Connectors ›")})
    elif conn.get("state") == "none":
        out["lines"].append({"text": "No connector.", "link": connectors_link(a, "Connect it in Settings → Connectors ›")})
    if a.get("sensitivity", "normal") != "normal":
        out["lines"].append({"text": "Not shown to guests: it's marked sensitive."})
    elif a.get("guest_shared"):
        text = "Shown to guests. They can't change it." if hubdata.guest_controls_forbidden(a) else "Shown to guests."
        out["lines"].append({"text": text, "link": connectors_link(a, "Change in Settings → Connectors ›")})
    else:
        out["lines"].append({"text": "Not shown to guests.", "link": connectors_link(a, "Change in Settings → Connectors ›")})
    now = view["now"]
    out["events"] = [{"when": when(e["at"], now, tz), "label": e.get("label") or "Event", "text": e.get("text") or ""}
                     for e in a.get("recent_events") or ()]
    out["undelivered"] = a.get("undelivered") or ""
    return out


def change_rows(a, view, tz, limit=None):
    from bdh_sdk import appliances as ap

    t = _base_type(a)
    u = hub_units.units(view.get("units"))
    now = view["now"]
    out = []
    for r in (a.get("changes") or ())[: limit or None]:
        ctl = r.get("control", "")
        lbl = {"mode": "Mode", "setpoint": "Temperature", "vacation": "Vacation", "power": "Power",
               "brightness_pct": "Brightness", "feed": "Feed"}.get(ctl, "Setting")
        v = r.get("value")
        if ctl == "mode":
            vt = mode_word(a, v)
        elif ctl == "setpoint":
            vt = value_text(t, "setpoint", v, u)
        elif ctl == "brightness_pct":
            vt = f"{v}%"
        elif isinstance(v, bool):
            vt = "On" if v else "Off"
        else:
            vt = labels.words(v)
        result = None
        if r.get("state"):
            rt = ap.result_text(r["state"], r.get("reason"), device=labels.TYPES.get(t, {}).get("noun", ""))
            result = {"icon": RESULT_ICONS.get(rt.icon, "info"), "words": rt.words, "tone": rt.tone, "detail": rt.detail}
        out.append({"when": when(r["at"], now, tz), "what": f"{lbl} → {vt}", "who": r.get("who") or "",
                    "forced": bool(r.get("forced")), "result": result})
    return out


def detail(a, view, role):
    tz, u, now = tzinfo(view), hub_units.units(view.get("units")), view["now"]
    c = card(a, view, u, tz, role)
    t = c["type"]
    unreachable = bool(view.get("unreachable"))
    incidents = [incident_row(i, tz, now) for i in a.get("incidents") or ()] if role == ADMIN else []
    from . import charts as charts_mod

    out = {
        "card": c, "role": role, "now_facts": now_facts(a, u, tz) if c["show_values"] and a.get("values") else [],
        "incidents": incidents, "controls": controls(a, view, u, tz, role, unreachable),
        "charts": charts_mod.chart_list(a) if c["show_values"] and a.get("values") else [],
        "changes": change_rows(a, view, tz, 3) if role == ADMIN else [],
        "has_more_changes": role == ADMIN and len(a.get("changes") or ()) > 3,
        "about": about(a, view, tz, role) if role == ADMIN else None,
        "readings": readings(a, u, tz, now) if role == ADMIN and c["show_values"] else [],
        "unreachable": unreachable, "vendor": None,
    }
    vendor = a.get("vendor")
    if vendor and t == "pet_feeder/1":
        out["vendor"] = {"text": "Feeding, schedules and portions are in", "link": nav(
            vendor.get("nav", "hub_app"), f"{vendor['title']} ›", vendor.get("args", ()))}
    elif vendor and t == "lights/1":
        out["vendor"] = {"text": "Patterns and colours are in", "link": nav(
            vendor.get("nav", "hub_app"), f"{vendor['title']} ›", vendor.get("args", ()))}
    return out


def find(view, key):
    for a in view.get("appliances") or ():
        if a["key"] == key:
            return a
    return None


def identity_fields(a):
    out = []
    for f in a.get("identity") or ():
        src = {"device": "From the device", "connector": "From its connector", "admin": "Edited here",
               "hub": "From the hub"}.get(f.get("source"), "From its connector")
        out.append({"name": f["name"], "label": f.get("label") or labels.words(f["name"]), "value": f["value"],
                    "source": src, "edited": bool(f.get("edited")), "masked": bool(f.get("masked"))})
    return out


# -- the tile (ux §6) ----------------------------------------------------------------------------------

def tile_line(view, role):
    """``(text, level)`` for the home tile, for this role. Never "All good" on stale data."""
    if view is None or view.get("unreachable"):
        return "Can't check right now", "warn"
    cards = overview(view, role)["cards"]
    hub = open_hub_incidents(view, role)
    bad = [c for c in cards if c["verdict"] != "good"]
    if len(bad) + len(hub) > 1:
        return f"{len(bad) + len(hub)} need a look", "warn"
    if hub:
        return f"Hub: {labels.VERDICT_LOWER[_hub_verdict(hub[0])]}", "warn"
    if not cards:
        return ("No appliances yet", "info") if role == ADMIN else ("Nothing shared", "info")
    if bad:
        c = bad[0]
        return f"{c['name']}: {labels.VERDICT_LOWER.get(c['verdict'], 'needs a look')}", "warn"
    if role == ADMIN:
        maint = [c for c in cards if c.get("maint")]
        if maint:
            return f"{maint[0]['name']}: maintenance due", "info"
    return "All good", "info"


def ranges():
    return [("24h", "24 hours", timedelta(hours=24), 300), ("7d", "7 days", timedelta(days=7), 1800),
            ("30d", "30 days", timedelta(days=30), 7200)]
