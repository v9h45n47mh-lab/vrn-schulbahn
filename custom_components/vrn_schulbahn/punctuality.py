"""Archive daily VRN observations for selected journeys."""
import json

from .efa import timestamp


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
