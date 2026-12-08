"""Plain words for appliance readings (interim until the hub's ``view`` carries ``label``).

SDK 0.66 contracts have no sensor labels, so the app keeps its own table. When
0.67's ``view`` sends ``values[s].label`` the app uses that and this table goes
(plan §7.1). ``tests/test_words.py`` checks every sensor of every shipped
contract has a label here, so a new sensor can't reach a screen as a key.
"""

#: Every sensor of the shipped base contracts, by contract base type.
SENSOR_LABELS = {
    "water_heater/1": {
        "online": "Online", "mode": "Mode", "hot_water_pct": "Hot water", "upper_tank_temp": "Tank (top)",
        "lower_tank_temp": "Tank (bottom)", "ambient_temp": "Room air", "evaporator_temp": "Evaporator",
        "suction_temp": "Suction line", "discharge_temp": "Discharge line", "power_w": "Power",
        "compressor_on": "Compressor", "element_on": "Elements", "setpoint": "Set to",
        "alarm_codes": "Alarm codes", "mode_setting": "Mode setting", "vacation_on": "Vacation",
    },
    "heat_pump/1": {
        "online": "Online", "working_mode": "Working mode", "operation": "Doing now", "compressor_on": "Compressor",
        "compressor_hz": "Compressor speed", "supply_temp": "Supply", "return_temp": "Return",
        "delta_t": "Temperature rise", "inlet_temp": "Water in", "outlet_temp": "Water out", "tank_temp": "Tank",
        "outdoor_temp": "Outdoor", "setpoint": "Set to", "power_w": "Power", "heat_out_w": "Heat out",
        "cop": "Efficiency", "cop_source": "Efficiency from", "flow_lpm": "Flow", "fan_rpm": "Fan speed",
        "eev_steps": "Expansion valve", "defrost_on": "Defrosting", "fault_codes": "Fault codes",
    },
    "lights/1": {"online": "Online", "on": "Power", "brightness_pct": "Brightness"},
    "pet_feeder/1": {
        "online": "Online", "feeding": "Feeding now", "food_low": "Food low", "last_fed_at": "Last fed",
        "last_fed_portions": "Last portions",
    },
}

#: How a sensor's number is shown: "temp" (hub units), "delta" (a temperature difference), "pct",
#: "power" (W or kW), "cop", "time" (an epoch reading), or a plain unit suffix.
SENSOR_KIND = {
    "upper_tank_temp": "temp", "lower_tank_temp": "temp", "ambient_temp": "temp", "evaporator_temp": "temp",
    "suction_temp": "temp", "discharge_temp": "temp", "setpoint": "temp", "supply_temp": "temp",
    "return_temp": "temp", "inlet_temp": "temp", "outlet_temp": "temp", "tank_temp": "temp", "outdoor_temp": "temp",
    "delta_t": "delta", "hot_water_pct": "pct", "brightness_pct": "pct", "power_w": "power", "heat_out_w": "power",
    "cop": "cop", "last_fed_at": "time", "compressor_hz": " Hz", "fan_rpm": " rpm", "flow_lpm": " L/min",
    "eev_steps": " steps", "last_fed_portions": "portions",
}

#: The water heater's mode words and their one line, for the modes ``water_heater/1`` names. The Mode
#: control shows only the modes the appliance's control declares (``controls.mode.values``), in this order;
#: a mode not listed here gets :func:`words` and no line. Generic words, never a vendor's marketing name.
MODE_ORDER = ("eco", "heat_pump", "high_demand", "electric", "off")
MODE_WORDS = {"off": "Off", "eco": "Eco", "heat_pump": "Heat pump", "high_demand": "High demand",
              "electric": "Electric"}
#: The lines compare a hybrid heater's modes with each other ("uses the most power"), so they are shown only
#: when the control offers a heat-pump mode. "Off" reads the same on any heater.
HYBRID_MODES = frozenset({"eco", "heat_pump", "high_demand"})
MODE_LINES = {
    "eco": "Heat pump first, elements when needed. The usual setting.",
    "heat_pump": "Heat pump only. Cheapest, slowest to reheat.",
    "high_demand": "Heat pump and elements. Fastest reheat, uses more power.",
    "electric": "Elements only. Uses the most power.",
    "off": "No heating. The tank cools down.",
}

#: The heat pump's ``operation`` in words (the card's big reading).
OPERATION_WORDS = {
    "heating": "Heating", "cooling": "Cooling", "hot_water": "Hot water", "dhw": "Hot water",
    "defrost": "Defrosting", "defrosting": "Defrosting", "idle": "Idle", "standby": "Idle", "off": "Off",
    "anti_freeze": "Freeze guard", "anti_legionella": "Hot-water cycle",
}

#: The heat pump's ``working_mode`` in words.
WORKING_MODE_WORDS = {
    "heating": "Heating", "cooling": "Cooling", "hot_water": "Hot water", "hot_water_heating": "Hot water and heating",
    "hot_water_cooling": "Hot water and cooling", "auto": "Automatic", "off": "Off",
}

#: Words for ``source`` ("via ESPHome").
SOURCE_WORDS = {"esphome": "ESPHome", "home_assistant": "Home Assistant", "ha": "Home Assistant",
                "cloud": "the maker's cloud", "connector": "its connector", "self": "its connector",
                "bridge": "Home Assistant", "hybrid": "ESPHome and its connector"}

#: The hub's verdict pill words (``appliances.views.VERDICT_LABELS``) plus the connector states.
VERDICT_WORDS = {"good": "Good", "check": "Worth a look", "problem": "Problem", "critical": "Urgent",
                 "unknown": "Offline", "not_set_up": "Not set up", "no_connector": "No connector",
                 "removing": "Being removed"}

#: The tile and summary say the verdict in lower case after a name ("Heat pump 2: urgent").
VERDICT_LOWER = {"check": "worth a look", "problem": "problem", "critical": "urgent", "unknown": "not updating",
                 "not_set_up": "not set up", "no_connector": "no connector", "removing": "being removed"}

#: Sort order: worst first (ux §2.1).
VERDICT_RANK = {"critical": 0, "problem": 1, "check": 2, "unknown": 3, "not_set_up": 4, "no_connector": 4,
                "removing": 5, "good": 6}

#: Pill icon per verdict.
VERDICT_ICON = {"good": "good", "check": "check", "problem": "warn", "critical": "warn", "unknown": "clock",
                "not_set_up": "unplug", "no_connector": "unplug", "removing": "unplug"}

#: Guest-safe headline per verdict (plan §2.2): never the hub's own text.
GUEST_HEADLINES = {"good": "Working normally.", "check": "Needs attention.", "problem": "Needs attention.",
                   "critical": "Needs attention.", "unknown": "Offline.", "not_set_up": "Not set up.",
                   "no_connector": "Not set up.", "removing": "Not set up."}

#: Incident severity words on alert rows.
SEVERITY_WORDS = {"maintenance": "Maintenance", "check": "Worth a look", "problem": "Problem", "critical": "Urgent"}

#: The M3 control-state notes (``appliances.control.ui._note``), word for word. ``{noun}`` is "heater",
#: ``{connector}`` the connector's title. ``link`` names the hub page (a ``data-bdh-nav`` name).
CONTROL_NOTES = {
    "gate_closed": {"text": "Control is off for this hub."},
    "not_allowed": {"text": "Control is off.", "link": "Allow it in Settings → Connectors ›",
                    "nav": "hub_settings_connectors"},
    "renew": {"text": "Control is off until you", "link": "allow it again in Settings → Connectors ›",
              "nav": "hub_settings_connectors"},
    "stopped": {"text": "The {connector} connector isn't running.", "link": "Settings → Apps ›",
                "nav": "hub_settings_apps"},
    "no_reading": {"text": "Waiting for its first reading."},
    "no_link": {"text": "Can't change it right now: the hub has no direct link to the {noun}."},
    "not_ready": {"text": "Waiting for the {noun} to report its settings."},
    "stale": {"text": "Can't change it right now: the {noun} isn't reporting."},
    "hub_unreachable": {"text": "Can't change it right now: can't reach the hub."},
}

#: Per type: glyph, the short noun ("heater") and the vendor app's name for its link.
TYPES = {
    "heat_pump/1": {"glyph": "heatpump", "noun": "heat pump", "title": "Heat pump"},
    "water_heater/1": {"glyph": "waterheater", "noun": "heater", "title": "Water heater"},
    "lights/1": {"glyph": "lights", "noun": "lights", "title": "Lights"},
    "pet_feeder/1": {"glyph": "feeder", "noun": "feeder", "title": "Pet feeder"},
}

#: Colours of state bands under the charts (values, not keys, are shown as words).
#: Band colours for values the app has no colour for (a connector's own modes), taken in the order the device
#: declares them, skipping any already used in that chart (ux §4, principle 0.6).
BAND_FALLBACK = ("#b9a3f5", "#f0a8c8", "#d9c49a", "#a3e0f5")
BAND_COLOURS = {
    "eco": "#9fd7b4", "heat_pump": "#8fd0c8", "high_demand": "#7cc4ff", "electric": "#f2c46d", "off": "#8796ad",
    True: "#f2c46d", False: "#3a4a66",
}


def label(contract, sensor):
    """The words for ``sensor`` of ``contract`` (a base type); never the key itself."""
    words = SENSOR_LABELS.get(contract, {}).get(sensor)
    if words:
        return words
    for table in SENSOR_LABELS.values():
        if sensor in table:
            return table[sensor]
    return "Other reading"


def words(value):
    """A string reading in words: "hot_water" -> "Hot water". Never shows an underscore."""
    text = str(value).replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "—"

#: Sensors whose end label is rounded like the big reading ("Hot water about 70%"), step in the sensor's unit.
#: The tap readout stays exact.
APPROX_END = {"hot_water_pct": 5}
