from datetime import timedelta

DOMAIN = "zte_mesh"
CONF_API = "api"
CONF_SCHEME = "scheme"
CONF_FINGERPRINT = "fingerprint"
CONF_TRACKING = "tracking"
CONF_DEVICES = "devices"
CONF_NODE_NAMES = "node_names"
CONF_CONTROLS = "controls"

SCAN_INTERVAL = timedelta(seconds=30)
CONSIDER_HOME = timedelta(minutes=1)
BUSY_RETRY_SECONDS = 120
DISCOVERY_RETRY = timedelta(hours=1)
IN_USE_GRACE = timedelta(minutes=30)
