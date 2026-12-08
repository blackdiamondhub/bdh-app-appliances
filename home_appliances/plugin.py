"""Appliances: the hub's appliances in their own app (milestone 8, plan §3).

Reads through the broker's appliance ops with the admin's grants. Mapping,
binding, sharing and approvals stay in the hub's Settings -> Connectors.
"""
from bdh_sdk import ALL_MODES, PluginSpec, Tile

spec = PluginSpec(
    id="home_appliances",
    app="home_appliances",
    urls="home_appliances.urls",
    tiles=(
        Tile("Appliances", "home_appliances_index", "home_appliances/hub/icon.svg",
             section="lodge", modes=ALL_MODES),
    ),
    status="home_appliances.homepage.status",
    api_version=2,
    # Named contracts: the SDK rejects appliances.control:* (plan §3.1). heat_pump/1 has no controls today;
    # listing it keeps a future control behind the same admin approval rather than a new manifest.
    permissions=(
        "appliances.read:*",
        "appliances.history:*",
        "appliances.control:water_heater/1",
        "appliances.control:lights/1",
        "appliances.control:pet_feeder/1",
        "appliances.control:heat_pump/1",
    ),
    network="none",
    lifecycle="on_demand",
    memory_mb=128,
    wake_every=900,
)
