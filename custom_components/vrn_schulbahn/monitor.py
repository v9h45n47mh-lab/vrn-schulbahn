"""Monitoring windows for saved timetable connections."""

from datetime import datetime, time, timedelta, timezone

from .efa import timestamp

LEAD = timedelta(minutes=30)
NEARBY = timedelta(minutes=10)


def scheduled_at(selection, day, zone):
    return datetime.combine(day, time.fromisoformat(selection["time"]), zone).astimezone(timezone.utc)


def is_active(now, planned, reference):
    return planned - LEAD <= now <= max(planned, reference)


def monitor_group(selection, scheduled, trips, previous_reference=None):
    selected = next((
        trip for trip in trips
        if timestamp(trip["scheduled_at"]) == scheduled and trip["lines"] == selection["lines"]
    ), None)
    if selected:
        reference = scheduled if selected["cancelled"] else timestamp(selected["departure"])
    else:
        reference = previous_reference or scheduled
    return {
        "selection": selection,
        "scheduled_at": scheduled.isoformat(),
        "reference": reference.isoformat(),
        "selected": selected,
        "alternatives": [
            trip for trip in trips if trip is not selected
            and abs(timestamp(trip["departure"]) - reference) <= NEARBY
        ],
    }
