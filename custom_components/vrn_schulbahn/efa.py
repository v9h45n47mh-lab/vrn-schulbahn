"""Parse journeys from the VRN EFA response."""
from datetime import datetime, timezone
from html.parser import HTMLParser


class MessageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())


def messages(leg, journey):
    result = []
    for item in [*journey.get("infos", []), *leg.get("infos", []),
                 *(hint for hint in leg.get("hints", []) if hint.get("type") != "Timetable")]:
        raw = item.get("content") or item.get("subtitle") or item.get("title")
        if isinstance(raw, str):
            parser = MessageText()
            parser.feed(raw)
            message = " ".join(parser.parts)
            if message and message not in result:
                result.append(message)
    return result



def cancelled(part):
    return part.get("isCancelled") is True or str(
        part.get("realtimeStatus", "")
    ).lower() in {"cancelled", "canceled"}


def timestamp(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc) if value else None


def station_name(stop):
    parent = stop.get("parent") or {}
    candidates = [parent.get("name"), parent.get("disassembledName"), stop.get("name"),
                  stop.get("disassembledName")]
    platform = str((stop.get("properties") or {}).get("platformName", "")).casefold()
    for name in candidates:
        if isinstance(name, str) and name.strip() and name.casefold() != platform and not name.strip().isdigit():
            return name
    return None


def itinerary_key(legs):
    return tuple(
        (leg.get("transportation", {}).get("id"),
         leg.get("transportation", {}).get("properties", {}).get("tripCode"),
         leg["origin"].get("id"), leg["destination"].get("id"),
         leg["origin"].get("departureTimeBaseTimetable")
         or leg["origin"].get("departureTimePlanned"))
        for leg in legs
    )


def select_journeys(payloads, start, end, zone):
    rows = {}
    for payload in payloads:
        journeys = payload.get("journeys")
        if not isinstance(journeys, list):
            raise ValueError("VRN hat keine auswertbare Fahrtenliste geliefert")
        for journey in journeys:
            legs = journey.get("legs", [])
            transit = [leg for leg in legs if leg.get("transportation", {}).get("number")]
            if not transit:
                continue

            first = transit[0]
            origin = first["origin"]
            destination = legs[-1]["destination"]
            planned = timestamp(origin.get("departureTimePlanned"))
            scheduled = timestamp(origin.get("departureTimeBaseTimetable")) or planned
            if scheduled is None:
                continue

            estimate = timestamp(origin.get("departureTimeEstimated"))
            prediction = estimate if first.get("isRealtimeControlled") or estimate != planned else None
            is_cancelled = cancelled(journey) or any(
                cancelled(part) for leg in transit for part in (leg, leg["origin"], leg["destination"])
            )
            departure = (planned or scheduled) if is_cancelled else (prediction or planned or scheduled)

            arrival_planned = timestamp(destination.get("arrivalTimePlanned"))
            arrival_scheduled = timestamp(destination.get("arrivalTimeBaseTimetable")) or arrival_planned
            arrival_estimate = timestamp(destination.get("arrivalTimeEstimated"))
            arrival_prediction = (
                arrival_estimate
                if legs[-1].get("isRealtimeControlled") or arrival_estimate != arrival_planned
                else None
            )
            arrival_actual = timestamp(destination.get("arrivalTimeActual"))
            arrival_prediction = arrival_actual or arrival_prediction
            arrival = arrival_prediction or arrival_planned or arrival_scheduled
            arrival_delay = (
                round((arrival_prediction - arrival_scheduled).total_seconds() / 60)
                if arrival_prediction and arrival_scheduled else None
            )
            alerts = list(dict.fromkeys(message for leg in legs for message in messages(leg, journey)))
            key = itinerary_key(transit)
            previous = rows.get(key)
            if previous:
                alerts = list(dict.fromkeys([*previous["messages"], *alerts]))
            properties = origin.get("properties", {})
            row = {
                "lines": [leg["transportation"]["number"] for leg in transit],
                "origin_name": station_name(origin),
                "destination_name": station_name(destination),
                "arrival_scheduled": arrival_scheduled.astimezone(zone).strftime("%H:%M") if arrival_scheduled else None,
                "scheduled": scheduled.astimezone(zone).strftime("%H:%M"),
                "scheduled_at": scheduled.isoformat(),
                "planned": (planned or scheduled).astimezone(zone).strftime("%H:%M"),
                "estimated": prediction.astimezone(zone).strftime("%H:%M") if prediction else None,
                "delay": round((prediction - scheduled).total_seconds() / 60) if prediction else None,
                "arrival": arrival.astimezone(zone).strftime("%H:%M") if arrival else None,
                "arrival_delay": arrival_delay,
                "arrival_at": arrival.isoformat() if arrival else None,
                "arrival_actual": arrival_actual is not None,
                "arrival_platform": transit[-1]["destination"].get("properties", {}).get("platformName"),
                "platform": properties.get("platformName"),
                "planned_platform": properties.get("plannedPlatformName"),
                "cancelled": is_cancelled,
                "messages": alerts,
                "departure": departure.isoformat(),
            }
            if previous and (previous["cancelled"] or
                             (previous["estimated"] and not prediction and not is_cancelled)):
                previous["messages"] = alerts
            else:
                rows[key] = row
    return sorted(
        (row for row in rows.values() if start <= timestamp(row["departure"]) <= end),
        key=lambda row: row["departure"],
    )
