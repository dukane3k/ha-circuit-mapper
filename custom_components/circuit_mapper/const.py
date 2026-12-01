"""Constants for Circuit Mapper."""

DOMAIN = "circuit_mapper"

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


def signal_update(entry_id: str) -> str:
    """Dispatcher signal for an entry's state changes."""
    return f"{DOMAIN}_update_{entry_id}"
