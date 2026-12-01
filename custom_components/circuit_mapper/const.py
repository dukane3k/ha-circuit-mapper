"""Constants for Circuit Mapper."""

DOMAIN = "circuit_mapper"
VERSION = "0.2.0"

CONF_BRANCH_SENSORS = "branch_sensors"
CONF_MAINS_SENSORS = "mains_sensors"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_SETTLE_SECONDS = "settle_seconds"

DEFAULT_NAME = "Circuit Mapper"
DEFAULT_THRESHOLD_W = 700
DEFAULT_SETTLE_SECONDS = 20
MIN_THRESHOLD_W = 100
MAX_THRESHOLD_W = 5000

BASELINE_SECONDS = 90
TICK_SECONDS = 1

EVENT_DETECTION = f"{DOMAIN}_detection"
STORAGE_VERSION = 1

KIND_MANUAL = "manual"
UNLABELED_LOCATION = "Unlabeled location"
UNMONITORED_LABEL = "Unmonitored circuit"

STATUS_PENDING = "needs_action"
STATUS_CONFIRMED = "completed"

# Phone notification action identifiers: <prefix><uid>
ACTION_CONFIRM = "CIRCUIT_MAPPER_CONFIRM_"
ACTION_DISCARD = "CIRCUIT_MAPPER_DISCARD_"
EVENT_MOBILE_ACTION = "mobile_app_notification_action"

# Frontend
PANEL_URL_PATH = "circuit-mapper"
STATIC_URL = "/circuit_mapper_static"
FRONTEND_FILE = "circuit-mapper.js"

# Sensor object_id endings that mark a channel's power sensor. What is left
# is the channel's base, shared with its other sensors (current, energy...).
POWER_SUFFIXES = ("_power", "_watts", "_watt", "_w")


def signal_update(entry_id: str) -> str:
    """Dispatcher signal for an entry's state changes."""
    return f"{DOMAIN}_update_{entry_id}"


def signal_live(entry_id: str) -> str:
    """Dispatcher signal for new power readings (panel only)."""
    return f"{DOMAIN}_live_{entry_id}"
