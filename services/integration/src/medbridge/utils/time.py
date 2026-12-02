from datetime import datetime, timezone


def iso_now() -> str:
    """Current UTC time as an ISO-8601 string with second precision (FHIR dateTime)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
