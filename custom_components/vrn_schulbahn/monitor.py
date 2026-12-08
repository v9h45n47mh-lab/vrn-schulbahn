"""Monitoring windows for saved timetable connections."""

from datetime import datetime, time, timedelta, timezone

from .efa import timestamp

DEFAULT_LEAD = timedelta(minutes=30)
MORNING_LEAD = timedelta(hours=1)


def scheduled_at(selection, day, zone):
    return datetime.combine(day, time.fromisoformat(selection["time"]), zone).astimezone(timezone.utc)


def is_active(now, planned, reference, selection):
    morning = selection["direction"] == "outbound" and selection["time"] < "12:00"
    lead = MORNING_LEAD if morning else DEFAULT_LEAD
    return planned - lead <= now <= max(planned, reference)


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
    }
