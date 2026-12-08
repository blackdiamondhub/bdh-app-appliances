"""Writes home_appliances/tests/fixtures/view/*.json (the app-local states of plan §6.3 / M8b-1).

Run from the repo root: ``python tools/make_fixtures.py``. The JSON is committed; this script is how it
was made, so a new state is one entry here. Times are offsets from ``now`` ("-3m") or ISO; epoch
readings (``last_fed_at``) are computed from NOW.
"""
import copy
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

OUT = Path(__file__).resolve().parent.parent / "home_appliances" / "tests" / "fixtures" / "view"
TZ = ZoneInfo("America/Vancouver")
NOW = "2026-12-08T10:27:00"
NOW_DT = datetime.fromisoformat(NOW).replace(tzinfo=TZ)


def epoch(hhmm):
    h, m = map(int, hhmm.split(":"))
    return NOW_DT.replace(hour=h, minute=m).timestamp()


HP1 = {
    "key": "arctic-hp1", "type": "heat_pump/1", "name": "Heat pump 1", "verdict": "good", "headline": "Working normally.",
    "connector": {"state": "bound", "title": "Arctic"}, "source": "connector", "guest_shared": True,
    "values": {
        "online": [True, "-1m"], "working_mode": ["hot_water_heating", "-1m"], "operation": ["heating", "-1m"],
        "compressor_on": [True, "-1m"], "compressor_hz": [58, "-1m"], "outlet_temp": [42.5, "-1m"],
        "inlet_temp": [37.8, "-1m"], "tank_temp": [45.2, "-1m"], "outdoor_temp": [-6.5, "-1m"],
        "setpoint": [45, "-1m"], "power_w": [2150, "-1m"], "heat_out_w": [6900, "-1m"], "cop": [3.2, "-1m"],
        "cop_source": ["calculated", "-1m"], "flow_lpm": [22.4, "-1m"], "fan_rpm": [640, "-1m"],
        "defrost_on": [False, "-1m"], "fault_codes": [[], "-1m"],
    },
    "identity": [
        {"name": "name", "label": "Name", "value": "Heat pump 1", "source": "admin", "edited": True},
        {"name": "room", "label": "Room", "value": "North wall", "source": "connector"},
        {"name": "model", "label": "Model", "value": "Arctic 040ZA", "source": "device"},
        {"name": "serial", "label": "Serial", "value": "••••••0412", "source": "device", "masked": True},
    ],
    "recent_events": [
        {"at": "-2h", "label": "Defrost finished", "text": "4 minutes"},
        {"at": "-5h", "label": "Defrost started"},
    ],
    "history": {"gaps": [["-14h", "-12h"]], "series": {"outdoor_temp": {"amp": 3}, "cop": {"amp": 0.6, "min": 1.2},
                                                        "power_w": {"amp": 700, "min": 0}, "heat_out_w": {"amp": 2000, "min": 0}}},
}

HP2 = copy.deepcopy(HP1)
HP2.update(key="arctic-hp2", name="Heat pump 2", verdict="check", headline="Water flow is lower than usual.")
HP2["values"].update(operation=["idle", "-1m"], compressor_on=[False, "-1m"], compressor_hz=[0, "-1m"],
                     power_w=[85, "-1m"], heat_out_w=[0, "-1m"], cop=[None, "-1m"], flow_lpm=[9.1, "-1m"],
                     outlet_temp=[38.0, "-1m"], inlet_temp=[37.1, "-1m"])
HP2["identity"][0].update(value="Heat pump 2")
HP2["identity"][3].update(value="••••••0977")
HP2["incidents"] = [{
    "id": 211, "severity": "check", "title": "Low water flow", "headline": "Water flow is lower than usual.",
    "text": "Flow has been under 12 L/min for 2 hours.",
    "steps": ["Check the strainer before the heat pump for debris.", "Make sure both isolation valves are fully open.",
              "If flow stays low, call the installer."],
    "guide": {"title": "Clean the water strainer", "url": "https://blackdiamondhub.github.io/howto/arctic-strainer",
              "args": ["arctic", "strainer"]},
    "opened_at": "-2h", "ackable": True,
}]
HP2["history"] = {"gaps": [], "series": {"flow_lpm": {"amp": 2}}}

HEATER = {
    "key": "rheem-wh", "type": "water_heater/1", "name": "Water heater", "verdict": "good", "headline": "Working normally.",
    "connector": {"state": "bound", "title": "Rheem"}, "source": "esphome", "guest_shared": False, "sensitivity": "normal",
    "values": {
        "online": [True, "-2m"], "mode": ["electric", "-2m"], "mode_setting": ["electric", "-2m"],
        "hot_water_pct": [72, "-2m"], "upper_tank_temp": [52.5, "-2m"], "lower_tank_temp": [38.4, "-2m"],
        "ambient_temp": [14.2, "-2m"], "evaporator_temp": [9.0, "-2m"], "suction_temp": [7.5, "-2m"],
        "discharge_temp": [61.0, "-2m"], "power_w": [0, "-2m"], "compressor_on": [False, "-2m"],
        "element_on": [False, "-2m"], "setpoint": [51.5, "-2m"], "alarm_codes": [[], "-2m"], "vacation_on": [False, "-2m"],
    },
    "control_state": "ok",
    "controls": {
        "mode": {"guest": False, "budget": "3 of 4 mode changes left today", "soft": True},
        "setpoint": {"guest": False, "budget": "5 of 6 temperature changes left today", "soft": True,
                     "grid": {"lo": 43.5, "hi": 60, "step": 0.5}},
        "vacation": {"guest": False},
    },
    "override": {"id": 77, "control": "mode", "intent": "eco", "reported": "electric", "since": "-40m"},
    "stay": "Guests are staying now. They'll notice a change in hot water.",
    "force_text": "This goes over today's limit, which protects the compressor. Send it anyway?",
    "incidents": [{
        "id": 305, "severity": "maintenance", "title": "Clean the air filter", "headline": "Clean the air filter.",
        "text": "", "due_text": "Due since Dec 1", "due_since": "-7d",
        "steps": ["Turn the heater to Off.", "Lift the filter out of the top cover.",
                  "Rinse it under the tap and let it dry.", "Put it back and set the mode again."],
        "guide": {"title": "Clean the air filter", "url": "https://blackdiamondhub.github.io/howto/rheem-filter",
                  "args": ["rheem", "filter"]},
        "ackable": True,
    }],
    "identity": [
        {"name": "name", "label": "Name", "value": "Water heater", "source": "admin", "edited": True},
        {"name": "room", "label": "Room", "value": "Mechanical room", "source": "connector"},
        {"name": "model", "label": "Model", "value": "Rheem ProTerra 50 gal", "source": "device"},
        {"name": "serial", "label": "Serial", "value": "••••••3417", "source": "device", "masked": True},
    ],
    "changes": [
        {"at": "-50m", "control": "mode", "value": "eco", "who": "Stefan", "state": "observed"},
        {"at": "-1d", "control": "setpoint", "value": 51.5, "who": "Stefan", "state": "observed"},
        {"at": "-3d", "control": "mode", "value": "high_demand", "who": "Stefan", "state": "observed", "forced": True},
        {"at": "-4d", "control": "vacation", "value": False, "who": "Stefan", "state": "timed_out"},
    ],
    "recent_events": [{"at": "-40m", "label": "Mode changed at the heater", "text": "Electric"}],
    "history": {"gaps": [["-9h", "-8h"]],
                "bands": {"mode_setting": [["-31d", "eco"], ["-3d", "high_demand"], ["-66h", "eco"], ["-40m", "electric"]]},
                "series": {"hot_water_pct": {"amp": 18, "min": 5, "max": 100}, "upper_tank_temp": {"amp": 4}}},
}

LIGHTS = {
    "key": "govee-deck", "type": "lights/1", "name": "Deck lights", "verdict": "good", "headline": "Working normally.",
    "connector": {"state": "bound", "title": "Govee"}, "source": "cloud", "guest_shared": True,
    "values": {"online": [True, "-4m"], "on": [True, "-4m"], "brightness_pct": [60, "-4m"]},
    "control_state": "ok",
    "controls": {"power": {"guest": True}, "brightness_pct": {"guest": True}},
    "vendor": {"title": "Govee", "nav": "hub_app", "args": ["govee"], "guest": True},
    "history": {"bands": {"on": [["-31d", False], ["-26h", True], ["-16h", False], ["-3h", True]]},
                "series": {"brightness_pct": {"amp": 20, "min": 0, "max": 100}}},
}

FEEDER = {
    "key": "petkit-cat", "type": "pet_feeder/1", "name": "Cat feeder", "verdict": "check", "headline": "Food is running low.",
    "connector": {"state": "bound", "title": "PetKit"}, "source": "cloud", "guest_shared": True,
    "values": {"online": [True, "-6m"], "feeding": [False, "-6m"], "food_low": [True, "-6m"],
               "last_fed_at": [epoch("07:30"), "-3h"], "last_fed_portions": [2, "-3h"]},
    "vendor": {"title": "PetKit", "nav": "hub_app", "args": ["petkit"], "guest": False},
    "history": {"feeds": {"times": ["07:30", "17:30"], "portions": 2},
                "bands": {"food_low": [["-31d", False], ["-20h", True]]}},
}

# Another vendor's plain electric tank (a made-up brand): two modes, no hot-water estimate, no vacation, and its
# own set-point grid in whole °F (110-140 °F; the hub sends grids in °C). Proves the pages follow what the
# appliance declares, never one vendor's model.
OTHER_HEATER = {
    "key": "tankco-wh", "type": "tankco.water_heater/1", "extends": "water_heater/1", "name": "Water heater", "verdict": "good", "headline": "Working normally.",
    "connector": {"state": "bound", "title": "TankCo"}, "source": "cloud", "guest_shared": False,
    "values": {"online": [True, "-3m"], "mode": ["electric", "-3m"], "mode_setting": ["electric", "-3m"],
               "upper_tank_temp": [53.9, "-3m"], "setpoint": [54.444444, "-3m"], "element_on": [True, "-3m"],
               # Its extension contract's own readings (the hub projects their definitions as sensor_defs).
               "tankco_anode_health_pct": [82, "-3m"], "tankco_inlet_water_temp": [9.5, "-3m"],
               "tankco_boost_minutes_left": [None, "-3m"]},
    "sensor_defs": {"tankco_anode_health_pct": {"kind": "num", "unit": "%", "label": "Anode rod"},
                    "tankco_inlet_water_temp": {"kind": "num", "unit": "°C", "label": "Cold water in"},
                    "tankco_boost_minutes_left": {"kind": "num", "unit": "min"}},
    "control_state": "ok",
    "controls": {
        # Two of the contract's modes, plus the connector's own Boost with its own words and line.
        "mode": {"guest": False, "budget": "4 of 4 mode changes left today",
                 "values": ["electric", "off", {"id": "boost", "label": "Boost",
                                                "description": "Both elements for an hour, then back to Electric."}]},
        "setpoint": {"guest": False, "budget": "6 of 6 temperature changes left today",
                     "grid": {"lo": 43.333333, "hi": 60.0, "step": 0.555556}},
    },
    "identity": [
        {"name": "name", "label": "Name", "value": "Water heater", "source": "connector"},
        {"name": "model", "label": "Model", "value": "TankCo E40", "source": "device"},
    ],
    "changes": [{"at": "-2d", "control": "setpoint", "value": 54.444444, "who": "Stefan", "state": "observed"}],
    "history": {"gaps": [], "bands": {"mode_setting": [["-31d", "electric"], ["-5h", "boost"], ["-4h", "electric"]]},
                "series": {"upper_tank_temp": {"amp": 3}}},
}

# A heat pump whose connector reports only the required readings and the water-out temperature.
MINIMAL_HP = {
    "key": "minimal-hp", "type": "heat_pump/1", "name": "Heat pump", "verdict": "good", "headline": "Working normally.",
    "connector": {"state": "bound", "title": "HeatCo"}, "source": "cloud", "guest_shared": False,
    "values": {"online": [True, "-1m"], "working_mode": ["heating", "-1m"], "operation": ["heating", "-1m"],
               "outlet_temp": [41.0, "-1m"]},
    "identity": [{"name": "name", "label": "Name", "value": "Heat pump", "source": "connector"}],
    "history": {"gaps": [], "series": {"outlet_temp": {"amp": 2.5}}},
}

TOP = {"rev": 41, "units": "metric", "tz": "America/Vancouver", "now": NOW, "found": [], "hub_incidents": []}


def fx(appliances, **top):
    out = copy.deepcopy(TOP)
    out["appliances"] = copy.deepcopy(appliances)
    out.update(top)
    return out


def variant(base, **changes):
    a = copy.deepcopy(base)
    a.update(copy.deepcopy(changes))
    return a


FIXTURES = {
    # Sun Peaks-like: both heat pumps, the heater with maintenance and an override, lights, the feeder.
    "sp_like": fx([HP1, HP2, HEATER, LIGHTS, FEEDER]),
    "empty_admin": fx([]),
    "guest_nothing": fx([variant(HP1, guest_shared=False), HEATER]),
    "guest_shared": {"base": "sp_like"},
    "no_connector_since": fx([variant(HP1, connector={"state": "none", "since": "-9d"}, values={}, verdict="unknown",
                                      headline=""), LIGHTS]),
    "mapping_error": fx([variant(HEATER, connector={"state": "mapping_error", "title": "Rheem",
                                                    "mapping_error": "Two readings are mapped to Tank (top). Pick one."},
                                 override=None, incidents=[]), HP1]),
    "not_set_up": fx([variant(HEATER, connector={"state": "not_set_up", "title": "Rheem"}, values={}, override=None,
                              incidents=[])]),
    "being_removed": fx([variant(HP2, removing=True, incidents=[]), HP1]),
    "found_one": fx([HP1, HP2], found=[{"connector": "Arctic", "count": 1}]),
    "incident_family_hidden_child": fx([variant(HP2, incidents=[dict(HP2["incidents"][0],
                                                                     hidden_text="1 more alert about this is only on the hub.",
                                                                     hidden_count=1, hidden_at="-90m",
                                                                     # The hub refuses to ack a family with a child
                                                                     # the caller can't see (plan §2.3).
                                                                     ackable=False)])]),
    "incident_history_only": fx([variant(HP1, verdict="check", headline="Some history is missing.", incidents=[{
        "id": 402, "severity": "check", "title": "History is missing for 2 hours",
        "text": "The hub didn't get readings from 10:00 PM to midnight.", "opened_at": "-12h", "ackable": True}])]),
    "incident_acked": fx([variant(HP2, incidents=[dict(HP2["incidents"][0], acknowledged_at="-30m",
                                                       acknowledged_by="Stefan")])]),
    "maintenance_due": fx([variant(HEATER, override=None, values=dict(HEATER["values"], mode=["eco", "-2m"],
                                                                     mode_setting=["eco", "-2m"]))]),
    "override_active": fx([variant(HEATER, incidents=[])]),
    "control_off_admin": fx([variant(HEATER, control_state="not_allowed", override=None, incidents=[])]),
    "control_stopped": fx([variant(HEATER, control_state="stopped", override=None, incidents=[],
                                   connector={"state": "stopped", "title": "Rheem"})]),
    "cap_reached": fx([variant(HEATER, override=None, incidents=[], controls=dict(
        HEATER["controls"], mode={"guest": False, "budget": "0 of 4 mode changes left today", "cap": True,
                                  "next_allowed_at": "+3h"}))]),
    "stale_offline": fx([variant(HP1, verdict="unknown", headline="",
                                 values={k: [v[0], "-3h"] for k, v in HP1["values"].items()},
                                 connector={"state": "stopped", "title": "Arctic"}),
                         variant(HEATER, verdict="unknown", headline="", override=None, incidents=[],
                                 values={k: [v[0], "-2h"] for k, v in HEATER["values"].items()})]),
    "urgent_unshared": fx([variant(HEATER, verdict="critical", headline="Leak detected under the tank.", override=None,
                                   incidents=[{"id": 509, "severity": "critical", "title": "Leak detected",
                                               "text": "The leak sensor under the tank is wet.", "opened_at": "-5m",
                                               "ackable": True}]), LIGHTS]),
    "hub_incident": fx([HP1, LIGHTS], hub_incidents=[{"id": 9, "severity": "problem",
                                                       "title": "Appliance history isn't saving",
                                                       "text": "The history database stopped answering at 9:12 AM.",
                                                       "opened_at": "-75m", "ackable": True}]),
    "hub_unreachable": {"base": "sp_like", "unreachable": True},
    "hub_down": {"base": "sp_like", "unreachable_without_values": True},
    "vendor_link": fx([LIGHTS, variant(FEEDER, vendor=dict(FEEDER["vendor"], guest=True), verdict="good",
                                       headline="Working normally.", values=dict(FEEDER["values"], food_low=[False, "-6m"]))]),
    "imperial": dict(fx([HP1, HEATER, LIGHTS]), units="imperial"),
    # The admin shares the Rheem connector with guests: guests see the heater (and its history) but never get a
    # control, even with every control marked for guests (the hub's hard rule for water_heater/1).
    "other_vendor_heater": dict(fx([OTHER_HEATER]), units="imperial"),
    "minimal_heat_pump": fx([MINIMAL_HP]),
    # Eight heat pumps on one overview: more sparklines than the history budget's burst (review round 3).
    "many_cards": fx([variant(HP1 if i % 2 else HP2, key=f"hp-{i}", name=f"Heat pump {i}", incidents=[])
                      for i in range(1, 9)]),
    # A heater whose connector declares two modes of its own: each band colour differs (ux §4, principle 0.6).
    "two_custom_modes": dict(fx([variant(OTHER_HEATER, controls=dict(OTHER_HEATER["controls"], mode=dict(
        OTHER_HEATER["controls"]["mode"], values=OTHER_HEATER["controls"]["mode"]["values"] + [
            {"id": "holiday", "label": "Holiday", "description": "Keeps the tank warm while you're away."}])),
        history=dict(OTHER_HEATER["history"], bands={"mode_setting": [
            ["-31d", "electric"], ["-14h", "holiday"], ["-9h", "electric"], ["-6h", "boost"], ["-4h", "electric"]]}))]),
        units="imperial"),
    "guest_heater": fx([variant(HEATER, guest_shared=True, controls={
        n: dict(c, guest=True) for n, c in HEATER["controls"].items()}), LIGHTS]),
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    for name, data in FIXTURES.items():
        (OUT / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(FIXTURES)} fixtures to {OUT}")


if __name__ == "__main__":
    main()
