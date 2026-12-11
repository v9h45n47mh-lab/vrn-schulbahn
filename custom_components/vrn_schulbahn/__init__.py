"""VRN Schulbahn Home Assistant integration."""
import asyncio
from datetime import date, datetime, time, timedelta, timezone
import logging
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .efa import select_journeys, timestamp
from .punctuality import archive_groups, connection_key
from .monitor import is_active, monitor_group, scheduled_at

DOMAIN = "vrn_schulbahn"
VERSION = "1.3.10"
NEXT_DAY_DELAY = timedelta(minutes=15)
FRONTEND_URL = "/vrn_schulbahn"
CARD_URL = f"{FRONTEND_URL}/vrn-schulbahn-card.js"
SENSOR = "sensor.vrn_schulbahn"
URL = "https://trias.vrn.de/vrn/XML_TRIP_REQUEST2"
ZONE = ZoneInfo("Europe/Berlin")
LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required("origin"): vol.All(vol.Coerce(str), vol.Match(r"^\d+$")),
        vol.Required("destination"): vol.All(vol.Coerce(str), vol.Match(r"^\d+$")),
        vol.Required("school_free_calendars"): vol.All(cv.entity_ids, vol.Length(min=1)),
        vol.Optional("line", default="S3"): cv.string,
        vol.Optional("departure_times"): vol.All(
            cv.ensure_list, vol.Length(min=1),
            [vol.Match(r"^(?:[01]\d|2[0-3]):[0-5]\d$")], vol.Unique()
        ),
        vol.Optional("tolerance_minutes", default=2): vol.All(int, vol.Range(min=0, max=10)),
    }),
}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass, config):
    settings = config[DOMAIN]
    calendars = settings["school_free_calendars"]
    session = async_get_clientsession(hass)
    lock = asyncio.Lock()
    store = Store(hass, 1, f"{DOMAIN}.selections")
    saved = await store.async_load() or {}
    selections = saved.get("selections", [])
    intervals = saved.get("intervals", {"before": 1, "after": 1})
    archive_store = Store(hass, 1, f"{DOMAIN}.journey_history")
    archive = await archive_store.async_load() or {}
    route_id = (settings["origin"], settings["destination"])

    async def statistics(_call):
        return {"connections": [
            {"selection": selection, "days": archive.get(connection_key(route_id, selection), {})}
            for selection in selections
        ]}

    display_store = Store(hass, 1, f"{DOMAIN}.display.{route_id[0]}.{route_id[1]}")
    restored = await display_store.async_load() or []
    snapshot = {"intervals": intervals, "selections": selections, "groups": [
        group for group in restored if group["selection"] in selections
    ]}
    directions = ("outbound", "return")
    time_schema = vol.Match(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    selection_schema = {
        vol.Required("direction"): vol.In(directions),
        vol.Required("time"): time_schema,
        vol.Required("lines"): vol.All([vol.All(str, vol.Length(min=1, max=50))],
                                      vol.Length(min=1, max=12)),
    }

    def display_trips():
        station_names = {"6000373": "Böhl-Iggelheim Bahnhof", "6002080": "Ludwigshafen Hbf"}
        trips = []
        for group in snapshot["groups"]:
            item = group["selection"]
            if item not in selections or not group["selected"]:
                continue
            trip = group["selected"] or {}
            departure = trip.get("departure") or group["scheduled_at"]
            arrival = timestamp(group.get("arrival_at") or trip.get("arrival_at"))
            visible_until = (arrival + NEXT_DAY_DELAY if arrival and not trip.get("cancelled")
                             else timestamp(departure))
            origin, destination = route_id if item["direction"] == "outbound" else route_id[::-1]
            trips.append({**trip, "visible_until": visible_until.isoformat(), "departure": departure, "scheduled": item["time"],
                          "lines": item["lines"], "missing": not trip,
                          "origin_name": station_names.get(origin) or trip.get("origin_name"),
                          "destination_name": station_names.get(destination) or trip.get("destination_name")})
        trips.sort(key=lambda trip: timestamp(trip["departure"]))
        return trips

    def publish(status, **details):
        snapshot.update(status=status, **details)
        if "groups" in details:
            display_store.async_delay_save(lambda: snapshot["groups"], 5)
        display = dict(snapshot)
        display["display_trips"] = display_trips()
        display["groups"] = []
        for group in snapshot["groups"]:
            day = timestamp(group["scheduled_at"]).astimezone(ZONE).date().isoformat()
            record = archive.get(connection_key(route_id, group["selection"]), {}).get(day, {})
            display["groups"].append({**group, "observation": record})
        hass.states.async_set(SENSOR, status, display)

    async def fetch_journeys(when, direction, realtime):
        origin, destination = settings["origin"], settings["destination"]
        if direction == "return":
            origin, destination = destination, origin
        local = when.astimezone(ZONE)
        params = {
            "outputFormat": "RapidJSON", "name_origin": origin,
            "type_origin": "stop", "name_destination": destination,
            "type_destination": "stop", "itdDate": local.strftime("%Y%m%d"),
            "itdTime": local.strftime("%H%M"), "useRealtime": "1" if realtime else "0",
            "locationServerActive": "1", "calcNumberOfTrips": "8",
            "tripReductionMacro": "1",
        }
        async with session.get(URL, params=params, timeout=aiohttp.ClientTimeout(total=20)) as response:
            response.raise_for_status()
            return await response.json(content_type=None)

    async def query(anchors, direction, realtime, start, end):
        payloads = await asyncio.gather(*(
            fetch_journeys(anchor, direction, realtime) for anchor in sorted(set(anchors))
        ), return_exceptions=True)
        for payload in payloads:
            if isinstance(payload, Exception):
                raise payload
        return select_journeys(payloads, start, end, ZONE)

    async def upcoming(_call):
        start = dt_util.utcnow()
        end = start + timedelta(hours=2)
        await refresh(start, manual=True)
        if snapshot.get("status") == "fetch_error":
            raise HomeAssistantError("Der VRN-Abruf ist fehlgeschlagen.")
        trips = [trip for trip in display_trips() if timestamp(trip["departure"]) <= end
                 and start < timestamp(trip["visible_until"])]
        return {"trips": trips, "checked_at": snapshot.get("last_success") if selections else None}

    async def load_timetable(call):
        try:
            day = date.fromisoformat(call.data["date"])
            start = scheduled_at({"time": call.data["time"]}, day, ZONE)
            end = start + timedelta(hours=2)
            trips = await query(
                [start + timedelta(minutes=minutes) for minutes in (0, 30, 60, 90, 120)],
                call.data["direction"], False, start, end,
            )
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as error:
            raise HomeAssistantError("Der VRN-Fahrplan konnte nicht geladen werden.") from error
        return {"trips": [
            {"time": trip["scheduled"], "lines": trip["lines"], "arrival": trip["arrival"]}
            for trip in trips if timestamp(trip["scheduled_at"]).astimezone(ZONE).date() == day
        ]}

    def current_targets(now, manual):
        last = timestamp(snapshot.get("last_success"))
        elapsed = now - last.replace(second=0, microsecond=0) if last else timedelta.max
        day = now.astimezone(ZONE).date()
        previous = {
            (group["selection"]["direction"], group["selection"]["time"],
             tuple(group["selection"]["lines"]), group["scheduled_at"]): group
            for group in snapshot["groups"]
        }
        targets = []
        for selection in selections:
            def lookup(day):
                planned = scheduled_at(selection, day, ZONE)
                key = (selection["direction"], selection["time"], tuple(selection["lines"]),
                       planned.isoformat())
                return planned, previous.get(key)

            service_day = day
            yesterday = day - timedelta(days=1)
            _, prior = lookup(yesterday)
            if prior and prior.get("arrival_at") and now < timestamp(prior["arrival_at"]) + NEXT_DAY_DELAY:
                service_day = yesterday
            planned, group = lookup(service_day)
            tomorrow = day + timedelta(days=1)
            next_planned, preview = lookup(tomorrow)
            arrival = timestamp(group.get("arrival_at")) if group else None
            due_check = arrival and now >= arrival and not group.get("arrival_checked")
            rollover = arrival and now >= arrival + NEXT_DAY_DELAY and not due_check
            missing_due = group is not None and not group["selected"] and not arrival and now >= planned
            preview_due = service_day == day and (rollover or missing_due) and not preview
            if service_day == day and (preview or preview_due or is_active(now, next_planned, next_planned, selection)):
                planned, group, service_day = next_planned, preview, tomorrow
                due_check = False
            reference = timestamp(group["reference"]) if group else planned
            arrival = timestamp(group.get("arrival_at")) if group else None
            window_end = arrival or reference
            if arrival and now > arrival:
                active = now < arrival + NEXT_DAY_DELAY
                minutes = intervals["after"]
            else:
                active = is_active(now, planned, window_end, selection)
                minutes = intervals["before"] if now < planned else 1
            active = service_day.weekday() < 5 and active and elapsed >= timedelta(minutes=minutes)
            overnight_due = (service_day == day and not group and prior and prior.get("arrival_at")
                             and timestamp(prior["arrival_at"]).astimezone(ZONE).date() == day
                             and now >= timestamp(prior["arrival_at"]) + NEXT_DAY_DELAY)
            bootstrap = service_day == day and group is None and now >= planned
            if manual or active or due_check or preview_due or overnight_due or bootstrap:
                targets.append((selection, planned, reference, service_day, bool(preview_due or due_check or overnight_due or bootstrap)))
        return targets

    async def is_school_day(day):
        if any(hass.states.get(entity) is None or
               hass.states.get(entity).state in (STATE_UNKNOWN, STATE_UNAVAILABLE)
               for entity in calendars):
            raise HomeAssistantError("Schulkalender nicht verfügbar")
        midnight = datetime.combine(day, time.min, ZONE)
        events = await hass.services.async_call(
            "calendar", "get_events",
            {"entity_id": calendars, "start_date_time": midnight.isoformat(),
             "end_date_time": (midnight + timedelta(days=1)).isoformat()},
            blocking=True, return_response=True,
        )
        return not any(events[entity]["events"] for entity in calendars)

    async def refresh(now, manual=False):
        now = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
        if lock.locked() and not manual:
            return
        async with lock:
            targets = current_targets(now, manual)
            if not targets:
                return
            if not manual:
                try:
                    school_days = {day: await is_school_day(day) for day in {item[3] for item in targets if not item[4]}}
                except Exception as error:
                    LOGGER.debug("Schulkalender konnten nicht gelesen werden: %s", error)
                    publish("calendar_error")
                    return
                targets = [target for target in targets if target[4] or school_days[target[3]]]
                if not targets:
                    publish("school_free")
                    return
            targets = current_targets(now, True)
            publish("refreshing")
            try:
                fresh = []
                step = timedelta(minutes=30)
                for direction in directions:
                    selected = [item for item in targets if item[0]["direction"] == direction]
                    if not selected:
                        continue
                    bounds = [value for _, planned, reference, _, _ in selected
                              for value in (planned, reference)]
                    anchors = [value + offset for value in bounds for offset in (-step, timedelta(), step)]
                    trips = await query(anchors, direction, True, min(bounds) - 2 * step,
                                        max(bounds) + 2 * step)
                    groups = [monitor_group(item, planned, trips, reference)
                              for item, planned, reference, _, _ in selected]
                    for group in groups:
                        old = next((entry for entry in snapshot["groups"]
                                    if entry["selection"] == group["selection"]
                                    and entry["scheduled_at"] == group["scheduled_at"]), {})
                        trip = group["selected"] or {}
                        last = old.get("arrival_at")
                        use_new = trip.get("arrival_at") and (
                            not last or trip.get("arrival_actual") or
                            (not old.get("arrival_actual") and
                             (trip.get("arrival_delay") is not None or not old.get("arrival_live"))))
                        group["arrival_at"] = trip["arrival_at"] if use_new else last
                        group["arrival_actual"] = trip.get("arrival_actual") if use_new else old.get("arrival_actual")
                        group["arrival_live"] = trip.get("arrival_delay") is not None if use_new else old.get("arrival_live")
                        if group["arrival_at"]:
                            group["arrival_checked"] = bool(group["arrival_actual"] or
                                now >= timestamp(group["arrival_at"]))
                        if not trip and old.get("selected") and now >= timestamp(old["reference"]):
                            group["selected"] = old["selected"]
                    fresh.extend(groups)
                    # A first lookup after departure can establish today's absence in this refresh.
                    today = now.astimezone(ZONE).date()
                    tomorrow = today + timedelta(days=1)
                    next_checks = [(group["selection"], scheduled_at(group["selection"], tomorrow, ZONE))
                                   for group in groups if not group["selected"] and not group["arrival_at"]
                                   and timestamp(group["scheduled_at"]).astimezone(ZONE).date() == today
                                   and now >= timestamp(group["scheduled_at"])]
                    if next_checks:
                        times = [planned for _, planned in next_checks]
                        next_trips = await query(times, direction, True, min(times) - 2 * step,
                                                 max(times) + 2 * step)
                        fresh.extend(monitor_group(item, planned, next_trips) for item, planned in next_checks)
            except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as error:
                LOGGER.debug("VRN-Abruf fehlgeschlagen: %s", error)
                publish("fetch_error")
                return

            keys = {(group["scheduled_at"], group["selection"]["direction"],
                     tuple(group["selection"]["lines"])) for group in fresh}
            groups = [
                group for group in snapshot["groups"]
                if (group["scheduled_at"], group["selection"]["direction"],
                    tuple(group["selection"]["lines"])) not in keys
            ] + fresh
            if archive_groups(archive, route_id, fresh, now, ZONE):
                archive_store.async_delay_save(lambda: archive, 1)
            checked_at = dt_util.now().isoformat()
            for group in fresh:
                group["checked_at"] = checked_at
            publish("ready", groups=groups, last_success=checked_at)

    async def set_intervals(call):
        nonlocal intervals
        updated = {key: call.data[key] for key in ("before", "after")}
        async with lock:
            await store.async_save({"selections": selections, "intervals": updated})
            intervals = updated
            publish(snapshot["status"], intervals=intervals)

    async def update_selection(call):
        nonlocal selections
        item = {key: call.data[key] for key in ("direction", "time", "lines")}
        async with lock:
            updated = [selection for selection in selections if selection != item]
            if not call.data["remove"]:
                updated.append(item)
            if len(updated) > 24:
                raise HomeAssistantError("Maximal 24 Verbindungen können beobachtet werden.")
            updated.sort(key=lambda selection: (selection["direction"], selection["time"]))
            await store.async_save({"selections": updated, "intervals": intervals})
            selections = updated
            publish(snapshot["status"], selections=updated, groups=[
                group for group in snapshot["groups"] if group["selection"] in updated
            ])

    async def scheduled(now):
        local = now.astimezone(ZONE)
        if not lock.locked():
            groups = [
                group for group in snapshot["groups"]
                if timestamp(group["scheduled_at"]).astimezone(ZONE).date() >= local.date()
                or timestamp(group["reference"]) >= now
                or (group.get("arrival_at") and now < timestamp(group["arrival_at"]) + NEXT_DAY_DELAY + timedelta(minutes=2))
            ]
            if len(groups) != len(snapshot["groups"]):
                publish("ready" if groups else "idle", groups=groups,
                        last_success=snapshot.get("last_success") if groups else None)
        await refresh(now)

    async def manual_refresh(_call):
        await refresh(dt_util.now(), manual=True)

    await hass.http.async_register_static_paths([
        StaticPathConfig(
            FRONTEND_URL,
            str(Path(__file__).with_name("frontend")),
            False,
        ),
    ])
    add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
    hass.services.async_register(DOMAIN, "upcoming", upcoming, supports_response=SupportsResponse.ONLY)
    publish("idle")
    hass.services.async_register(DOMAIN, "statistics", statistics,
                                 supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "refresh", manual_refresh)
    hass.services.async_register(DOMAIN, "set_intervals", set_intervals, schema=vol.Schema({
        vol.Required("before"): vol.All(int, vol.Range(min=1, max=60)),
        vol.Required("after"): vol.All(int, vol.Range(min=1, max=15)),
    }))
    hass.services.async_register(DOMAIN, "timetable", load_timetable, schema=vol.Schema({
        vol.Required("direction"): vol.In(directions),
        vol.Required("date"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
        vol.Required("time"): time_schema,
    }), supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "set_connection", update_selection, schema=vol.Schema({
        **selection_schema, vol.Optional("remove", default=False): bool,
    }))
    async_track_time_change(hass, scheduled, second=0)
    return True
