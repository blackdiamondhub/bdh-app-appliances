from bdh_sdk import ALL_MODES, PluginSpec, Setting, Tile
from bdh_sdk.plugins import BOOL, SECRET, STR

spec = PluginSpec(
    id="home_appliances",
    app="home_appliances",
    urls="home_appliances.urls",
    tiles=(
        Tile("Appliances", "home_appliances_index", "home_appliances/hub/icon.svg",
             section="lodge", modes=ALL_MODES, subtitle="Example device"),
    ),
    status="home_appliances.homepage.status",
    tools="home_appliances.assistant.tools",
    run_tool="home_appliances.assistant.run_tool",
    settings=(
        Setting("device_name", "Device name", type=STR, default="Example switch"),
        Setting("api_token", "Service token", type=SECRET,
                help="Optional example secret. Read with bdh_sdk.secrets, never app_setting."),
        Setting("guest_control", "Allow guest control", type=BOOL, default=False,
                help="Applies equally to the page and voice tools."),
    ),
    api_version=2,
    permissions=(),
    network="none",
    lifecycle="on_demand",
    memory_mb=96,
)
