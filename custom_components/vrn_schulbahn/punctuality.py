"""Estimate departures from the last five calendar days of VRN observations."""
import json
from datetime import timedelta

from .efa import timestamp


def apply_history(trips, history, route, now, zone):
    today = now.astimezone(zone).date()
    cutoff = (today - timedelta(days=5)).isoformat()
    day_key = today.isoformat()
    for old_day in list(history):
        if old_day < cutoff:
            del history[old_day]

    for trip in trips:
        scheduled = timestamp(trip["scheduled_at"])
        service_day = scheduled.astimezone(zone).date()
        key = json.dumps([*route, trip["scheduled"], trip["lines"]], ensure_ascii=False)
        if trip["cancelled"]:
            history.get(service_day.isoformat(), {}).pop(key, None)
            continue
        if trip["estimated"] is not None:
            # One latest near-departure observation per journey and day.
            distance = now - timestamp(trip["departure"])
            if service_day == today and -timedelta(minutes=5) <= distance <= timedelta(hours=2):
                history.setdefault(day_key, {})[key] = trip["delay"]
            continue

        earliest = (service_day - timedelta(days=5)).isoformat()
        samples = [values[key] for day, values in history.items()
                   if earliest <= day < service_day.isoformat() and key in values]
        if not samples:
            continue
        mean = round(sum(samples) / len(samples))
        departure = scheduled + timedelta(minutes=mean)
        trip["history_delay"] = mean
        trip["history_days"] = len(samples)
        trip["history_time"] = departure.astimezone(zone).strftime("%H:%M")
        trip["departure"] = departure.isoformat()
    trips.sort(key=lambda trip: trip["departure"])


def connection_key(route, selection):
    return json.dumps([*route, selection["direction"], selection["time"], selection["lines"]])


def archive_groups(archive, route, groups, now, zone):
    changed = False
    for group in groups:
        scheduled = timestamp(group["scheduled_at"])
        day = scheduled.astimezone(zone).date()
        if day > now.astimezone(zone).date():
            continue
        days = archive.setdefault(connection_key(route, group["selection"]), {})
        key = day.isoformat()
        previous = days.get(key, {})
        record = dict(previous)
        trip = group["selected"]
        if trip:
            if trip["cancelled"]:
                record = {"cancelled": True}
            elif trip["delay"] is not None or trip["arrival_delay"] is not None:
                record.pop("cancelled", None)
                for field in ("delay", "arrival_delay"):
                    if trip[field] is not None:
                        record[field] = trip[field]
                if trip["arrival_delay"] is not None:
                    record["arrival"] = trip["arrival"]
        if key not in days or record != previous:
            days[key] = record
            changed = True
    return changed
