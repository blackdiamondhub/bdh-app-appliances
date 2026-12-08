"""History charts as inline SVG (ux §4, UI rule 54). No JS library.

The page asks for a chart at its own pixel width (``api/chart?w=``), so text
is drawn at real size at every width: 16 px axis text, 17 px line labels on the
wall, smaller on a phone. At most two lines, each labelled at its right end with
its last value; the second is dashed. Gaps are a light band with "No data",
never a bridged line. Modes, on/off and food low are a labelled band under the
axis.
"""
import json
import math
from datetime import datetime, timedelta, timezone as dt_timezone
from html import escape

from bdh_sdk import units as hub_units

from . import hubdata, labels, present

#: The curated charts per type (ux §4): id, title, lines [(sensor | [fallbacks], label)], band sensor.
CHARTS = {
    "heat_pump/1": [
        {"id": "water", "title": "Water temperature", "lines": [(["outlet_temp", "supply_temp"], "Water out"),
                                                               (["inlet_temp", "return_temp"], "Water in")]},
        {"id": "outdoor", "title": "Outdoor", "lines": [(["outdoor_temp"], "Outdoor")]},
        {"id": "power", "title": "Power and heat", "lines": [(["power_w"], "Power"), (["heat_out_w"], "Heat out")]},
        {"id": "cop", "title": "Efficiency", "lines": [(["cop"], "Efficiency")]},
    ],
    "water_heater/1": [
        {"id": "tank", "title": "Hot water", "lines": [(["hot_water_pct"], "Hot water"), (["upper_tank_temp"], "Tank")],
         "band": "mode_setting"},
    ],
    "lights/1": [
        {"id": "light", "title": "Brightness", "lines": [(["brightness_pct"], "Brightness")], "band": "on"},
    ],
    "pet_feeder/1": [
        {"id": "feeds", "title": "Feeds", "kind": "feeds", "band": "food_low"},
    ],
}

RANGES = {k: (title, span, step) for k, title, span, step in present.ranges()}
COLOURS = ("l1", "l2")


def specs_for(a):
    """The curated charts ``a`` can draw: each needs one line sensor (or its band, or feeds) that ``a``'s
    connector reports; a missing optional sensor drops only its own line, a chart with none of them goes.
    A chart whose first line is missing takes the first reported line's name ("Tank", not "Hot water")."""
    out = []
    for c in CHARTS.get(present._base_type(a), ()):
        if c.get("kind") == "feeds":
            if present.has(a, "last_fed_at"):
                out.append(c)
            continue
        lines = [(names, lbl) for names, lbl in c["lines"] if _reported(a, names)]
        if not lines:
            continue
        spec = dict(c, lines=lines)
        if lines[0] is not c["lines"][0] and lines[0][0] != c["lines"][0][0]:
            spec["title"] = lines[0][1]
        if spec.get("band") and not _reported(a, [spec["band"]]):
            spec["band"] = None
        out.append(spec)
    return out


def chart_list(a):
    return [{"id": c["id"], "title": c["title"]} for c in specs_for(a)]


def _spec(a, chart_id):
    for c in specs_for(a):
        if c["id"] == chart_id:
            return c
    raise KeyError(chart_id)


# -- scales --------------------------------------------------------------------------------------------

def nice_step(raw):
    """The smallest round step at least ``raw`` (UI rule 54: ticks step evenly in round numbers).

    Whole-number steps are 1, 2, 3 or 5 times a power of ten (0, −3, −6; 0, 20, 40; 0, 25, 50 is not
    offered below 25, so no tick is ever a rounded 2.5). Fractional steps are 0.1, 0.2 or 0.5 times a power
    of ten, so every label needs exactly the decimals the step has (:func:`step_decimals`)."""
    mag = 10 ** math.floor(math.log10(raw))
    if mag >= 1:
        mults = (1, 2, 3, 5, 10) if mag < 10 else (1, 2, 2.5, 3, 5, 10)
    else:
        mults = (1, 2, 5, 10)
    return next(round(m * mag, 9) for m in mults if m * mag >= raw - 1e-12)


def step_decimals(step):
    """Decimals a tick label needs to show ``step``'s multiples exactly ("0", "0.2", "0.05")."""
    for d in range(0, 4):
        if abs(step * 10 ** d - round(step * 10 ** d)) < 1e-6:
            return d
    return 3


MIN_STEP = 0.01  # no axis steps finer than hundredths: a nearly flat line gets a calm axis, not "23.657"


def _nice(lo, hi, n=4):
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    if hi - lo < MIN_STEP * n:
        mid = (lo + hi) / 2
        lo, hi = mid - MIN_STEP * n / 2, mid + MIN_STEP * n / 2
    step = nice_step((hi - lo) / n)
    lo2 = math.floor(lo / step + 1e-9) * step
    hi2 = math.ceil(hi / step - 1e-9) * step
    ticks, i = [], 0
    while lo2 + i * step <= hi2 + step * 0.01:
        ticks.append(round(lo2 + i * step, 6))
        i += 1
    return round(lo2, 6), round(hi2, 6), ticks, step


def _convert(sensor, values, u, scale_from=None):
    """Values in the hub's units, and the unit text for labels.

    ``scale_from`` picks W or kW from a wider set of values (all lines of one chart), so lines of
    one kind never end up in different units.
    """
    kind = labels.SENSOR_KIND.get(sensor)
    if kind == "temp":
        return [None if v is None else (v * 9 / 5 + 32 if u.imperial else v) for v in values], u.temp_unit
    if kind == "power":
        big = max((abs(v) for v in (values if scale_from is None else scale_from) if v is not None), default=0) >= 1000
        return ([None if v is None else (v / 1000.0 if big else v) for v in values], " kW" if big else " W")
    if kind == "pct":
        return values, "%"
    return values, ""


def _fmt(v, unit, step=None):
    if v is None:
        return present.DASH
    if step is not None:  # an axis tick: exactly the decimals the step has ("0 kW", "0.5", "25%")
        text = f"{v:.{step_decimals(step)}f}"
    elif unit in (" kW",):
        text = f"{v:.1f}"
    elif unit == "":
        text = f"{v:.1f}"
    else:
        text = f"{round(v)}"
    return text.replace("-", "−") + unit


def _tick_label(dt, range_key, tz):
    local = dt.astimezone(tz)
    if range_key == "24h":
        return f"{local.hour % 12 or 12} {'AM' if local.hour < 12 else 'PM'}"
    if range_key == "7d":
        return f"{local:%a}"
    return f"{local:%b} {local.day}"


def _ticks(since, until, range_key, tz, max_ticks):
    """Round local times across the range: every few hours, every day or every few days."""
    span_h = {"24h": [2, 3, 4, 6, 8, 12], "7d": [24, 48], "30d": [24 * 3, 24 * 5, 24 * 7, 24 * 10]}[range_key]
    hours = span_h[-1]
    total_h = (until - since).total_seconds() / 3600
    for h in span_h:
        if total_h / h <= max_ticks:
            hours = h
            break
    local = since.astimezone(tz)
    out = []
    if hours < 24:
        t = local.replace(minute=0, second=0, microsecond=0)
        while t <= until:
            if t >= since and t.hour % hours == 0:
                out.append(t)
            t = (t.astimezone(dt_timezone.utc) + timedelta(hours=1)).astimezone(tz)
        return out
    days = hours // 24
    d = local.date()
    i = 0
    while True:
        t = datetime(d.year, d.month, d.day, tzinfo=tz)
        if t > until:
            return out
        if t >= since:
            if i % days == 0:
                out.append(t)
            i += 1
        d = d + timedelta(days=1)


def _readout_time(ts, range_key, tz):
    dt = datetime.fromtimestamp(ts, dt_timezone.utc)
    if range_key == "24h":
        return present.clock(dt, tz)
    local = dt.astimezone(tz)
    return f"{local:%a} {local:%b} {local.day}, {present.clock(dt, tz)}"


# -- drawing -------------------------------------------------------------------------------------------

def _frame(width, height, phone):
    axis_font = 14 if phone else 16
    label_font = 15 if phone else 17
    x0 = 50 if phone else 62
    x1 = width - 8
    top = 28 if phone else 34
    return {"x0": x0, "x1": x1, "top": top, "axis_font": axis_font, "label_font": label_font}


def band_palette(a, sensor, segments=()):
    """``{value: colour}`` for one chart's band (ux §4, principle 0.6): known values keep their own colour; every
    other value takes the next of :data:`labels.BAND_FALLBACK` not already used, in the order the device
    declares its modes (then any value only the history has, oldest first), so no two values in one chart
    share a colour while the fallback set lasts."""
    seen = []
    if sensor in ("mode_setting", "mode"):
        ctl = ((a or {}).get("controls") or {}).get("mode") or {}
        seen += present.enum_values(present._base_type(a or {}), "mode", ctl)
    seen += [v for _t0, _t1, v in segments or () if v is not None]
    out, used, unknown = {}, set(), []
    for v in dict.fromkeys(x for x in seen if not isinstance(x, bool) and isinstance(x, (str, int))):
        if v == "off" or v in labels.BAND_COLOURS:
            out[v] = "#3a4a66" if v == "off" else labels.BAND_COLOURS[v]
            used.add(out[v])
        else:
            unknown.append(v)
    free = [c for c in labels.BAND_FALLBACK if c not in used] or list(labels.BAND_FALLBACK)
    for i, v in enumerate(unknown):
        out[v] = free[i % len(free)]
    return out


def _band_colour(v, palette=None):
    """``(fill, dark)``: the segment's colour and whether its text needs the light ink."""
    if isinstance(v, bool):
        return ("#f2c46d", False) if v else ("#3a4a66", True)
    if v == "off":
        return "#3a4a66", True
    if palette and v in palette:
        return palette[v], False
    return labels.BAND_COLOURS.get(v, labels.BAND_FALLBACK[0]), False


#: The current value's word under the band (when its segment is too short for it): size and the height it adds.
UNDER_SIZE, UNDER_H = 13, 18
END_SIZE = 16  # the wall's band word in the end-label column (bold, label colour)


def _band_svg(segments, since, until, f, y, h, sensor, phone, a=None, label_x=None, width=None):
    """``(svg, extra height)``: the band under the axis. Gaps say "No data"; the current value is labelled at
    the band's right end (like the lines' end labels). When its segment is too short for the word, the word
    moves out of the band, so nothing is ever painted over it (an older short segment, a Boost hour, stays
    visible): on the wall into the end-label column (``label_x``, the line labels' x), centred on the band,
    16 px bold, no extra height; on phone (no such column) under the band, right-aligned at the plot's edge,
    13 px muted, and the chart grows by :data:`UNDER_H` (ux §4)."""
    palette = band_palette(a, sensor, segments)
    span = (until - since).total_seconds()
    pw = f["x1"] - f["x0"]
    size = 13 if phone else 14
    items = []
    for t0, t1, v in segments:
        x = f["x0"] + (t0 - since.timestamp()) / span * pw
        w = max(0.0, (t1 - t0) / span * pw)
        if w >= 0.5:
            items.append((x, w, v))
    out, words = [], []
    for x, w, v in items:
        if v is None:
            out.append(f'<rect class="bgap" x="{x:.1f}" y="{y}" width="{w:.1f}" height="{h}"/>')
            words.append((x, w, "No data", "gp"))
            continue
        colour, dark = _band_colour(v, palette)
        out.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{h}" fill="{colour}"/>')
        words.append((x, w, _band_word(sensor, v, a), "dk" if dark else ""))
    # The current value: the last segment, if it reaches the end of the range.
    tag_left, extra = f["x1"] + 1, 0
    if items and items[-1][0] + items[-1][1] >= f["x1"] - 1:
        x, w, v = items[-1]
        word, ink = words[-1][2], words[-1][3]
        if word:
            tw = len(word) * size * 0.58 + 12
            if tw > w and label_x is not None and not phone:  # wall: the end-label column, beside the band
                ew = len(word) * END_SIZE * 0.6
                x = max(f["x1"] + 4, min(label_x, (width or label_x + ew) - ew - 2))
                out.append(f'<text class="bt be" x="{x:.1f}" y="{y + h / 2 + END_SIZE * 0.36:.1f}" '
                           f'text-anchor="start" font-size="{END_SIZE}">{escape(word)}</text>')
            elif tw > w:  # phone: under the band, never over it
                extra = UNDER_H
                out.append(f'<text class="bt bu" x="{f["x1"]:.1f}" y="{y + h + UNDER_SIZE + 2:.1f}" '
                           f'text-anchor="end" font-size="{UNDER_SIZE}">{escape(word)}</text>')
            else:
                tag_left = f["x1"] - tw
                out.append(f'<text class="bt cur{" " + ink if ink else ""}" x="{f["x1"] - 6:.1f}" '
                           f'y="{y + h / 2 + size * 0.36:.1f}" text-anchor="end" font-size="{size}">{escape(word)}</text>')
        words = words[:-1]
    for x, w, word, ink in words:
        need = len(word) * size * 0.58 + 10
        if word and w > need and x + need < tag_left:
            out.append(f'<text class="bt{" " + ink if ink else ""}" x="{x + 6:.1f}" y="{y + h / 2 + size * 0.36:.1f}" '
                       f'font-size="{size}">{escape(word)}</text>')
    return "".join(out), extra


def _band_word(sensor, v, a=None):
    if sensor in ("mode_setting", "mode"):
        return present.mode_word(a or {}, v)
    if sensor == "on":
        return "On" if v else "Off"
    if sensor == "food_low":
        return "Food low" if v else ""
    return labels.words(v)


def _band_title(sensor):
    return {"mode_setting": "Mode", "mode": "Mode", "on": "On and off", "food_low": "Food low"}.get(sensor, "")


MAX_POINTS = 600  # about one sample per 2.7 px at 1600 wide; keeps the SVG and the readout list small


def _bucket(raw, since_ts, span_s, n):
    """At most ``n`` points: the mean of the samples in each time bucket (all-None stays None, so gaps survive)."""
    if len(raw) <= n:
        return [p[0] for p in raw], [p[1] for p in raw]
    buckets = {}
    for t, v in raw:
        i = min(n - 1, max(0, int((t - since_ts) / span_s * n)))
        buckets.setdefault(i, []).append((t, v))
    ts, vs = [], []
    for i in sorted(buckets):
        rows = buckets[i]
        nums = [v for _t, v in rows if isinstance(v, (int, float)) and not isinstance(v, bool)]
        ts.append(sum(t for t, _v in rows) / len(rows))
        vs.append(sum(nums) / len(nums) if nums else None)
    return ts, vs


def _scales(series):
    """One y scale per series; two series share one only when their units match."""
    shared = len(series) == 2 and series[0]["unit"] == series[1]["unit"]
    scales = []
    for i, s in enumerate(series):
        if i == 1 and shared:
            scales.append(scales[0])
            continue
        present_vals = [v for v in s["v"] if v is not None]
        lo_v = min(present_vals) if present_vals else 0
        hi_v = max(present_vals) if present_vals else 1
        if s["unit"] == "%":
            lo_v, hi_v = 0, 100
        if shared:
            other = [v for v in series[1]["v"] if v is not None]
            lo_v, hi_v = min([lo_v] + other), max([hi_v] + other)
        pad = (hi_v - lo_v) * 0.1 or 1
        if s["unit"] == "%":
            pad = 0
        lo_p, hi_p = lo_v - pad, hi_v + pad
        # Padding never crosses zero: all-positive data (power, flow) never gets a negative axis.
        if lo_v >= 0 > lo_p:
            lo_p = 0
        if hi_v <= 0 < hi_p and lo_v < 0:
            hi_p = 0
        scales.append(_nice(lo_p, hi_p, 4))
    return scales


#: A chart the hub's history budget refused for now (ux §3.14). Never "No data": that means nothing was recorded.
THROTTLED = "Couldn't load just now"


def render(hub, a, view, chart_id, range_key, width, phone=False, geometry=None):
    """``{"svg", "points", "title", "aria", "empty", "retry", "note", "x0", "x1"}`` for one chart of ``a``.

    ``geometry`` (``{"x0", "x1"}``) forces the plot's left and right edges, so stacked charts line up
    (``render_all``). A chart with nothing to draw is ``empty`` with a one-line ``note`` and no SVG; one the
    hub's history budget refused right now is also ``retry`` ("Couldn't load just now", "Try again"; ux §3.14). A refusal
    (:class:`hubdata.NoAccess`) is never drawn around: it propagates, and the page drops its history.
    """
    try:
        return _render(hub, a, view, chart_id, range_key, width, phone, geometry)
    except hubdata.Throttled:
        spec = _spec(a, chart_id)
        return {"svg": "", "points": [], "title": spec["title"], "aria": f"{spec['title']}: {THROTTLED}",
                "band_title": "", "empty": True, "retry": True, "note": THROTTLED, "x0": None, "x1": None}


def _reported(a, sensors):
    """The sensors of ``sensors`` that ``a`` reports, in order: the hub is only asked for those (budget)."""
    values = a.get("values") or {}
    return [s for s in sensors if s in values]


def _render(hub, a, view, chart_id, range_key, width, phone=False, geometry=None):
    contract = present._base_type(a)
    spec = _spec(a, chart_id)
    title_r, span, step = RANGES[range_key]
    tz, u = present.tzinfo(view), hub_units.units(view.get("units"))
    until = view["now"]
    since = until - span
    width = max(280, min(int(width or 900), 1920))
    band = spec.get("band")
    band_h = 0 if not band else (26 if phone else 30)
    plot_h = 180 if phone else (230 if contract == "heat_pump/1" else 270)
    # Data first: the right margin is sized to the line labels (ux §4: labels at the line's end).
    feeds, series = None, []
    if spec.get("kind") == "feeds":
        feeds = hub.feeds(a["key"], since, until)
    else:
        for sensors, lbl in spec["lines"]:
            raw, chosen = [], sensors[0]
            for s in _reported(a, sensors):
                raw = hub.series(a["key"], s, since, until, step)
                if raw:
                    chosen = s
                    break
            ts, vs = _bucket(raw, since.timestamp(), span.total_seconds(), MAX_POINTS)
            series.append({"label": lbl, "sensor": chosen, "t": ts, "raw": vs})
        series = [s for s in series if any(v is not None for v in s["raw"])]  # all gaps is no line
        # Lines of one kind share one unit (85 W of power next to 6.9 kW of heat is one kW axis, not two).
        joint = [v for s in series for v in s["raw"]]
        for s in series:
            same_kind = all(labels.SENSOR_KIND.get(o["sensor"]) == labels.SENSOR_KIND.get(s["sensor"]) for o in series)
            s["v"], s["unit"] = _convert(s["sensor"], s["raw"], u, joint if same_kind else None)
    if (feeds is not None and not feeds) or (feeds is None and not series):
        what = "feeds" if feeds is not None else "data"
        return {"svg": "", "points": [], "title": spec["title"], "aria": f"{spec['title']}, last {title_r}: no {what}",
                "band_title": "", "empty": True, "retry": False, "note": f"No {what} in the last {title_r}",
                "x0": None, "x1": None}
    scales = _scales(series) if series else []
    f = _frame(width, plot_h, phone)
    gaps = _gaps(series[0], until.timestamp()) if series else []
    # A second line in another unit gets its own axis on the right (never drawn against the first's).
    right_axis = len(scales) == 2 and scales[1] is not scales[0]
    r_w = 0
    if right_axis:
        r_w = round(max(len(_fmt(tv, series[1]["unit"], scales[1][3])) for tv in scales[1][2]) * f["axis_font"] * 0.58 + 12)
    for s in series:
        last = next((v for v in reversed(s["v"]) if v is not None), None)
        approx = labels.APPROX_END.get(s["sensor"])
        if last is not None and approx:  # "Hot water about 70%", like the big reading; the readout stays exact
            s["end"] = f"{s['label']} about {_fmt(approx * round(last / approx), s['unit'])}"
        else:
            s["end"] = f"{s['label']} {_fmt(last, s['unit'])}" if last is not None else ""
    longest = max((len(s["end"]) for s in series), default=0)
    if longest:
        reserve = longest * f["label_font"] * 0.56 + 14
        if phone or reserve > width * 0.34:
            s_lab_inside = True  # too narrow to reserve a right margin: a legend above the plot instead
        else:
            s_lab_inside = False
            f["x1"] = width - reserve - r_w
    else:
        s_lab_inside = True
    if s_lab_inside:
        f["x1"] -= r_w
    if series:
        # Room for the widest tick label ("−15°C", "15.0 kW"), so the axis never clips it.
        widest = max(len(_fmt(tv, series[0]["unit"], scales[0][3])) for tv in scales[0][2])
        f["x0"] = max(f["x0"], round(widest * f["axis_font"] * 0.58 + 14))
    if geometry:
        f["x0"], f["x1"] = geometry["x0"], geometry["x1"]
    # Legend layout (narrow charts): entries left to right, wrapping to a new row; the plot moves down per row.
    legend, lx, row = [], 8, 0
    # "No data" tags sit in a row of their own just above the plot (rule 54); on a narrow chart that row is
    # between the legend and the top tick, and a legend always keeps LEGEND_CLEAR px above the top tick.
    tag_h = f["axis_font"] + 8
    tag_row = (tag_h + 10) if gaps else 0  # the tag clears the top tick label by 2 px or more
    if s_lab_inside:
        for s in series:
            w_entry = 24 + len(s["end"]) * f["label_font"] * 0.56
            if lx > 8 and lx + w_entry > width - 8:
                lx, row = 8, row + 1
            legend.append((lx, row))
            lx += w_entry + 18
        f["top"] += row * (f["label_font"] + 8) + max(tag_row, LEGEND_CLEAR)
    elif gaps:
        f["top"] = max(f["top"], tag_row + 6)
    y_top, y_bot = f["top"], f["top"] + plot_h
    axis_y = y_bot + (20 if phone else 24)
    band_y = axis_y + 10
    height = (band_y + band_h + 6) if band else axis_y + 8
    pw = f["x1"] - f["x0"]
    tspan = span.total_seconds()

    def X(ts):
        return f["x0"] + (ts - since.timestamp()) / tspan * pw

    parts, points = [], []
    aria = f"{spec['title']}, last {title_r}"
    if spec.get("kind") == "feeds":
        if range_key == "24h":
            bars = [(t, p if p is not None else 1, p is None) for t, p in feeds]
            bar_w = max(6.0, min(18.0, pw / 48))
        else:
            per_day = {}
            for t, p in feeds:
                d = datetime.fromtimestamp(t, dt_timezone.utc).astimezone(tz).date()
                n, unknown = per_day.get(d, (0, False))
                per_day[d] = (n + (p or 1), unknown or p is None)
            bars = []
            for d, (n, unknown) in sorted(per_day.items()):
                mid = datetime(d.year, d.month, d.day, 12, tzinfo=tz).timestamp()
                bars.append((mid, n, unknown))
            bar_w = max(4.0, min(36.0, pw / (tspan / 86400) * 0.6))
        top = max([b[1] for b in bars] + [4])
        lo, hi, ticks, tstep = _nice(0, top, 4)
        ticks = [t for t in ticks if float(t).is_integer()]
        for tv in ticks:
            y = y_bot - (tv - lo) / (hi - lo) * plot_h
            parts.append(f'<line class="gl" x1="{f["x0"]}" x2="{f["x1"]}" y1="{y:.1f}" y2="{y:.1f}"/>')
            parts.append(f'<text class="ax" x="{f["x0"] - 8}" y="{y + 5:.1f}" text-anchor="end" '
                         f'font-size="{f["axis_font"]}">{int(tv)}</text>')
        for t, n, unknown in bars:
            x = X(t)
            if x < f["x0"] or x > f["x1"]:
                continue
            h = (n - lo) / (hi - lo) * plot_h
            parts.append(f'<rect class="bar{" unk" if unknown else ""}" x="{x - bar_w / 2:.1f}" y="{y_bot - h:.1f}" '
                         f'width="{bar_w:.1f}" height="{h:.1f}" rx="2"/>')
            unit = "feeds" if unknown else ("portion" if n == 1 else "portions")
            points.append({"x": round(x, 1), "t": f"{_readout_time(t, range_key, tz) if range_key == '24h' else _day_words(t, tz)} · {n} {unit}"})
        heading = "Portions per day" if range_key != "24h" else "Portions per feed"
        parts.insert(0, f'<text class="ht" x="{f["x0"]}" y="{y_top - 12}" font-size="{f["axis_font"]}">{heading}</text>')
        aria = f"Feeds, last {title_r}"
    else:
        if series:
            lo, hi, ticks, tstep = scales[0]
            for tv in ticks:
                y = y_bot - (tv - lo) / (hi - lo) * plot_h
                parts.append(f'<line class="gl" x1="{f["x0"]}" x2="{f["x1"]}" y1="{y:.1f}" y2="{y:.1f}"/>')
                parts.append(f'<text class="ax" x="{f["x0"] - 8}" y="{y + 5:.1f}" text-anchor="end" '
                             f'font-size="{f["axis_font"]}">{escape(_fmt(tv, series[0]["unit"], tstep))}</text>')
            if right_axis:
                lo2, hi2, ticks2, step2 = scales[1]
                parts.append(f'<line class="axl" x1="{f["x1"]}" x2="{f["x1"]}" y1="{y_top}" y2="{y_bot}"/>')
                for tv in ticks2:
                    y = y_bot - (tv - lo2) / (hi2 - lo2) * plot_h
                    parts.append(f'<line class="tk" x1="{f["x1"]}" x2="{f["x1"] + 4}" y1="{y:.1f}" y2="{y:.1f}"/>')
                    parts.append(f'<text class="ax2" x="{f["x1"] + 8}" y="{y + 5:.1f}" text-anchor="start" '
                                 f'font-size="{f["axis_font"]}">{escape(_fmt(tv, series[1]["unit"], step2))}</text>')
            s0 = series[0]
            for g0, g1 in gaps:
                x0g, x1g = X(g0), X(g1)
                parts.append(f'<rect class="gap" x="{x0g:.1f}" y="{y_top}" width="{x1g - x0g:.1f}" height="{plot_h}"/>')
            for tag in gap_tags([(X(g0), X(g1)) for g0, g1 in gaps], f["x0"], f["x1"], f["axis_font"]):
                ty = y_top - tag_h - 8
                parts.append(f'<g class="gaptag"><rect x="{tag["x"]:.1f}" y="{ty}" width="{tag["w"]:.1f}" '
                             f'height="{tag_h}" rx="{tag_h / 2:.0f}"/><text class="gapt" x="{tag["cx"]:.1f}" '
                             f'y="{ty + tag_h / 2 + f["axis_font"] * 0.36:.1f}" text-anchor="middle" '
                             f'font-size="{f["axis_font"]}">No data</text></g>')
            label_ys = []
            for i, s in enumerate(series):
                lo_s, hi_s = scales[i][0], scales[i][1]
                d, pen = [], False
                for t, v in zip(s["t"], s["v"]):
                    if v is None:
                        pen = False
                        continue
                    y = y_bot - (v - lo_s) / (hi_s - lo_s) * plot_h
                    d.append(f"{'L' if pen else 'M'}{X(t):.1f} {y:.1f}")
                    pen = True
                parts.append(f'<path class="{COLOURS[i]}" d="{"".join(d)}"/>')
                last = next(((t, v) for t, v in zip(reversed(s["t"]), reversed(s["v"])) if v is not None), None)
                if last is not None and s_lab_inside:
                    # Too narrow for labels at the line's end: a legend row above the plot, never over the data.
                    gx, grow = legend[i]
                    ly = y_top - 10 - max(tag_row, LEGEND_CLEAR) - (legend[-1][1] - grow) * (f["label_font"] + 8)
                    parts.append(f'<line class="{COLOURS[i]}" x1="{gx:.1f}" x2="{gx + 18:.1f}" y1="{ly - 5}" y2="{ly - 5}"/>')
                    parts.append(f'<text class="lab{i + 1}" x="{gx + 24:.1f}" y="{ly}" text-anchor="start" '
                                 f'font-size="{f["label_font"]}">{escape(s["end"])}</text>')
                elif last is not None:
                    ly = y_bot - (last[1] - lo_s) / (hi_s - lo_s) * plot_h + 6
                    ly = max(y_top + f["label_font"], min(ly, y_bot - 6))
                    for other in label_ys:
                        if abs(ly - other) < f["label_font"] + 4:
                            ly = other + f["label_font"] + 6 if ly >= other else other - f["label_font"] - 6
                    label_ys.append(ly)
                    lx, anchor = f["x1"] + r_w + 8, "start"
                    parts.append(f'<text class="lab{i + 1}" x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
                                 f'font-size="{f["label_font"]}">{escape(s["end"])}</text>')
            # Crosshair readout points: one per step on the first series' clock.
            for j, t in enumerate(s0["t"]):
                bits = []
                for s in series:
                    v = s["v"][j] if j < len(s["v"]) else None
                    bits.append(f"{s['label']} {_fmt(v, s['unit']) if v is not None else 'no data'}")
                if all(s["v"][j] is None for s in series if j < len(s["v"])):
                    bits = ["No data"]
                points.append({"x": round(X(t), 1), "t": f"{_readout_time(t, range_key, tz)} · " + " · ".join(bits)})
            # A tap anywhere inside a gap reads "2:10 AM · No data" (rule 54), not the reading at its edge.
            for g0, g1 in gaps:
                x0g, x1g = X(g0), X(g1)
                n = max(1, int((x1g - x0g) / 8))
                for k in range(1, n):
                    t = g0 + (g1 - g0) * k / n
                    points.append({"x": round(X(t), 1), "t": f"{_readout_time(t, range_key, tz)} · No data"})
            points.sort(key=lambda p: p["x"])
            aria = f"{' and '.join(s['label'] for s in series)}, last {title_r}"
    # The time axis.
    max_ticks = max(3, int(pw / (70 if range_key == "24h" else 80)))
    for tick in _ticks(since, until, range_key, tz, max_ticks):
        x = X(tick.timestamp())
        if x < f["x0"] + 10 or x > f["x1"] - 10:
            continue
        parts.append(f'<line class="tk" x1="{x:.1f}" x2="{x:.1f}" y1="{y_bot}" y2="{y_bot + 5}"/>')
        parts.append(f'<text class="ax" x="{x:.1f}" y="{axis_y}" text-anchor="middle" '
                     f'font-size="{f["axis_font"]}">{escape(_tick_label(tick, range_key, tz))}</text>')
    parts.append(f'<line class="axl" x1="{f["x0"]}" x2="{f["x1"]}" y1="{y_bot}" y2="{y_bot}"/>')
    if band:
        segs = hub.segments(a["key"], band, since, until) if _reported(a, [band]) else [
            [since.timestamp(), until.timestamp(), None]]
        band_svg, extra = _band_svg(segs, since, until, f, band_y, band_h, band, phone, a,
                                    label_x=None if phone else f["x1"] + r_w + 8, width=width)
        parts.append(band_svg)
        height += extra
        aria += f", with {_band_title(band).lower()} below"
    parts.append(f'<line class="xh" x1="0" x2="0" y1="{y_top}" y2="{y_bot}" visibility="hidden"/>')
    svg = (f'<svg class="ha-chart" xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(aria)}" '
           f'data-x0="{f["x0"]}" data-x1="{f["x1"]}">' + "".join(parts) + "</svg>")
    return {"svg": svg, "points": points, "title": spec["title"], "aria": aria,
            "band_title": _band_title(band) if band else "", "empty": False, "retry": False, "note": "",
            "x0": f["x0"], "x1": f["x1"]}


LEGEND_CLEAR = 8  # px between a legend above the plot and the top tick (ux r2 finding 3)


def _gaps(s0, until_ts):
    """``[(t0, t1)]`` where the first series has no value: from its last reading to its next one."""
    gaps, start = [], None
    for i, (t, v) in enumerate(zip(s0["t"], s0["v"])):
        if v is None and start is None:
            start = s0["t"][i - 1] if i else t
        elif v is not None and start is not None:
            gaps.append((start, t))
            start = None
    if start is not None:
        gaps.append((start, until_ts))
    return gaps


def gap_tags(spans, x0, x1, font):
    """One "No data" tag per gap (rule 54): centred on the gap, as wide as its word even when the gap is
    narrower, pushed back inside ``[x0, x1]``. ``spans`` are ``(left, right)`` in px; the answer is
    ``[{"x", "w", "cx"}]`` (left edge, width, text centre)."""
    w = round(len("No data") * font * 0.58 + 16, 1)
    out = []
    for left, right in spans:
        centre = (left + right) / 2
        x = min(max(centre - w / 2, x0), x1 - w)
        out.append({"x": x, "w": w, "cx": x + w / 2})
    return out


class _Memo:
    """The hub's history calls, each made once per request (``render_all`` draws every chart twice).

    A refusal is remembered too, so the second pass doesn't spend budget asking again. Lives for one
    request only: nothing read for one visitor is ever served to another."""

    def __init__(self, hub):
        self.hub, self.seen = hub, {}

    def _get(self, name, *args):
        key = (name,) + args
        if key not in self.seen:
            try:
                self.seen[key] = (True, getattr(self.hub, name)(*args))
            except (hubdata.Throttled, hubdata.NoAccess) as exc:
                self.seen[key] = (False, exc)
        ok, value = self.seen[key]
        if not ok:
            raise value
        return value

    def series(self, *args):
        return self._get("series", *args)

    def segments(self, *args):
        return self._get("segments", *args)

    def feeds(self, *args):
        return self._get("feeds", *args)


def render_all(hub, a, view, range_key, width, phone=False):
    """Every chart of ``a`` on one shared plot width and right gutter, so times line up down the stack
    (ux finding 5): the leftmost left edge any chart needs and the leftmost right edge."""
    memo = _Memo(hub)
    ids = [c["id"] for c in specs_for(a)]
    out = [render(memo, a, view, cid, range_key, width, phone) for cid in ids]
    drawn = [o for o in out if not o["empty"]]
    if len(drawn) > 1:
        geo = {"x0": max(o["x0"] for o in drawn), "x1": min(o["x1"] for o in drawn)}
        if any((o["x0"], o["x1"]) != (geo["x0"], geo["x1"]) for o in drawn):
            out = [o if o["empty"] else render(memo, a, view, cid, range_key, width, phone, geometry=geo)
                   for cid, o in zip(ids, out)]
    for cid, o in zip(ids, out):
        o["id"] = cid
    return out


def render_one(hub, a, view, chart_id, range_key, width, phone=False, geometry=None):
    """One chart (the page's "Try again"), on the plot edges the page's other charts use."""
    out = render(_Memo(hub), a, view, chart_id, range_key, width, phone, geometry=geometry)
    out["id"] = chart_id
    return out


def _day_words(ts, tz):
    local = datetime.fromtimestamp(ts, dt_timezone.utc).astimezone(tz)
    return f"{local:%a} {local:%b} {local.day}"


def points_json(points):
    return json.dumps(points, separators=(",", ":"))


def sparkline(hub, a, view, sensor):
    """A 24 h trend path for the card (wall only; no axis). ``None`` when there's nothing to draw."""
    until = view["now"]
    since = until - timedelta(hours=24)
    try:
        pts = hub.series(a["key"], sensor, since, until, 900)
    except (hubdata.Throttled, hubdata.NoAccess):
        return None
    vals = [v for _, v in pts if v is not None]
    if len(vals) < 2:
        return None
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-6:
        lo, hi = lo - 1, hi + 1
    w, h = 560.0, 40.0
    d, pen = [], False
    n = len(pts)
    for i, (_, v) in enumerate(pts):
        if v is None:
            pen = False
            continue
        x = i / (n - 1) * w
        y = 3 + h - (v - lo) / (hi - lo) * h
        d.append(f"{'L' if pen else 'M'}{x:.1f} {y:.1f}")
        pen = True
    return "".join(d)
