import {
  UI_CSS, bindUI, button, emptyState, escapeHtml, feedback, field, iconButton, loadingState, row, section, selectField,
} from "./family-ui/1.18.1/family-ui.js";

const clock = new Intl.DateTimeFormat("de-DE", {
  timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit",
});
const formatTime = (value) => clock.format(new Date(value));

function delayLabel(minutes) {
  return `${minutes > 0 ? "+" : ""}${minutes} min`;
}

function journeyRow(trip, observation = {}) {
  const saved = trip.delay == null && Number.isFinite(observation.delay);
  const cancelled = trip.cancelled || (trip.delay == null && trip.arrival_delay == null && observation.cancelled);
  const line = escapeHtml(trip.lines.join(" → "));
  const departurePlatform = trip.platform && !cancelled
    ? ` · Abfahrt Gleis ${escapeHtml(trip.platform)}` : "";
  const title = `<strong>${tomorrowPrefix(trip.scheduled_at)}Abfahrt ${escapeHtml(trip.scheduled)}</strong> · <strong>${line}</strong>${departurePlatform}`;
  const description = [];
  if (!cancelled) {
    const storedArrival = trip.arrival_delay == null && Number.isFinite(observation.arrival_delay);
    const arrivalTime = storedArrival ? observation.arrival ??
      (trip.arrival_at ? formatTime(Date.parse(trip.arrival_at) + observation.arrival_delay * 60000) : null) : trip.arrival;
    if (arrivalTime) {
      const arrivalStatus = storedArrival ? "zuletzt " + delayLabel(observation.arrival_delay) : trip.arrival_delay == null ? "Fahrplan"
        : trip.arrival_delay === 0 ? "pünktlich" : delayLabel(trip.arrival_delay);
      description.push(`<strong>Ankunft ${escapeHtml(arrivalTime)}</strong> (${escapeHtml(arrivalStatus)})`);
    }
    if (trip.arrival_platform) description.push(`Ankunft Gleis ${escapeHtml(trip.arrival_platform)}`);
  }
  if (trip.lines.length > 1) {
    const changes = trip.lines.length - 1;
    description.push(changes === 1 ? "1 Umstieg" : `${changes} Umstiege`);
  }



  let status = "";
  if (cancelled) status = feedback("Fällt aus", { kind: "error" });
  else if (trip.delay === 0) status = feedback("Abfahrt pünktlich", { kind: "success" });
  else if (trip.delay != null) status = feedback(`Abfahrt ${delayLabel(trip.delay)}`, { kind: "warning" });

  else if (saved) status = feedback(`Zuletzt ${delayLabel(observation.delay)}`, { kind: observation.delay > 0 ? "warning" : "success" });
  const warnings = [...trip.messages];
  if (!cancelled && trip.platform && trip.planned_platform && trip.platform !== trip.planned_platform) {
    warnings.unshift(`Gleiswechsel von ${trip.planned_platform} auf ${trip.platform}`);
  }
  const details = description.length ? `<small>${description.join(" · ")}</small>` : "";
  return `<div class="setting-row vrn-journey"><div class="row-text"><div>${title}</div>${details}</div><div class="toolbar">${status}</div></div>` +
    warnings.map((warning) => feedback(warning, { kind: "warning" })).join("");
}

const directions = [
  { value: "outbound", label: "Hinfahrt" },
  { value: "return", label: "Rückfahrt" },
];
const sameConnection = (a, b) => a.direction === b.direction && a.time === b.time
  && a.lines.length === b.lines.length && a.lines.every((line, index) => line === b.lines[index]);
function returnHeading(title, route) {
  for (const text of [route, title]) {
    const stops = text.split(/\s*(?:→|->|↔)\s*/);
    if (stops.length === 2 && stops.every(Boolean)) return `${stops[1]} → ${stops[0]}`;
  }
  return "Rückfahrt";
}

const cardCss = `
  .vrn-nav { display: flex; align-items: center; padding: 4px 8px; }
  .vrn-nav > :first-child { margin-inline-end: auto; }
  .vrn-journey > .toolbar { flex: 0 0 min(10rem, 42%); }
  .vrn-journey > .toolbar .fui-feedback { white-space: nowrap; padding-inline: 4px; }
  .vrn-journey .fui-feedback { box-sizing: border-box; width: 100%; text-align: center; }
`;
const berlinDay = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Europe/Berlin", year: "numeric", month: "2-digit", day: "2-digit",
});
const localDate = () => berlinDay.format(new Date());

function tomorrowPrefix(departure, today = localDate()) {
  if (!departure) return "";
  const day = new Date(departure);
  if (!Number.isFinite(day.getTime())) return "";
  const next = new Date(today + "T00:00:00Z");
  next.setUTCDate(next.getUTCDate() + 1);
  return berlinDay.format(day) === next.toISOString().slice(0, 10) ? "Morgen · " : "";
}

class VrnSchulbahnCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.search = { direction: "outbound", date: localDate(), time: "06:00" };
    this.timetable = null;
    this.shadowRoot.addEventListener("change", ({ target }) => {
      if (["vrn-before", "vrn-after"].includes(target.id)) {
        this.intervalDraft = { ...this.intervalDraft, [target.id.slice(4)]: Number(target.value) };
        this.intervalMessage = "";
        this.render();
        return;
      }
      const key = target.id?.replace("vrn-search-", "");
      if (target.id?.startsWith("vrn-search-") && Object.hasOwn(this.search, key)) {
        this.search[key] = target.value;
        this.timetable = null;
        this.render();
      }
    });
  }

  setConfig({ entity = "sensor.vrn_schulbahn", title = "S-Bahn zur Schule", route = "" } = {}) {
    this.config = { entity, title, route };
    this.render();
  }

  set hass(hass) {
    const previous = this.ha?.states[this.config?.entity];
    this.ha = hass;
    const current = hass.states[this.config?.entity];
    if (previous !== current) {
      this.render();
      if (this.showStats && current?.state === "ready") this.loadStats();
    }
  }

  connectedCallback() {
    this.displayDay = localDate();
    this.dayTimer = setInterval(() => {
      const day = localDate();
      if (day !== this.displayDay) {
        this.displayDay = day;
        this.render();
      }
    }, 1000 * 30);
    this.unbind = bindUI(this.shadowRoot, ({ action, data }) => {
      if (action === "refresh") this.refresh();
      if (action === "save-intervals") this.saveIntervals();
      if (action === "choose") {
        this.intervalDraft = null;
        this.intervalMessage = "";
        this.showStats = false;
        this.choosing = !this.choosing;
        this.render();
      }
      if (action === "journeys") {
        this.showStats = false;
        this.choosing = false;
        this.render();
      }
      if (action === "statistics") {
        this.showStats = true;
        this.choosing = false;
        this.render();
        if (this.showStats) this.loadStats();
      }
      if (action === "timetable") this.loadTimetable();
      if (action === "add-trip") this.setConnection(this.timetable?.[Number(data.index)], false);
      if (action === "remove-trip") this.setConnection(this.selections[Number(data.index)], true);
    });
    this.render();
  }

  disconnectedCallback() {
    clearInterval(this.dayTimer);
    this.unbind?.();
  }

  getCardSize() {
    return 3;
  }

  async refresh() {
    if (!this.ha || this.pending) return;
    this.pending = true;
    this.actionError = "";
    this.render();
    try {
      await this.ha.callService("vrn_schulbahn", "refresh");
    } catch {
      this.actionError = "Manueller Abruf fehlgeschlagen.";
    } finally {
      this.pending = false;
      this.render();
    }
  }

  get selections() {
    return this.ha?.states[this.config.entity]?.attributes.selections ?? [];
  }

  async loadTimetable() {
    if (this.editing || !this.search.date || !this.search.time) return;
    this.editing = true;
    this.selectionError = "";
    this.timetable = null;
    this.render();
    try {
      const result = await this.ha.callWS({
        type: "call_service", domain: "vrn_schulbahn", service: "timetable",
        service_data: this.search, return_response: true,
      });
      this.timetable = result.response.trips.map((trip) => ({
        ...trip, direction: this.search.direction,
      }));
    } catch {
      this.selectionError = "Der Fahrplan konnte nicht geladen werden.";
    } finally {
      this.editing = false;
      this.render();
    }
  }

  async setConnection(trip, remove) {
    if (this.editing || !trip) return;
    this.editing = true;
    this.selectionError = "";
    this.render();
    try {
      const { direction, time, lines } = trip;
      await this.ha.callService("vrn_schulbahn", "set_connection", { direction, time, lines, remove });
    } catch {
      this.selectionError = "Die Auswahl konnte nicht gespeichert werden.";
    } finally {
      this.editing = false;
      this.render();
    }
  }

  async saveIntervals() {
    this.editing = true;
    this.render();
    try {
      await this.ha.callService("vrn_schulbahn", "set_intervals", {
        ...this.ha.states[this.config.entity].attributes.intervals, ...this.intervalDraft,
      });
      this.intervalDraft = null;
      this.intervalMessage = "Intervalle gespeichert.";
    } catch (error) {
      this.intervalMessage = error.message || "Speichern fehlgeschlagen.";
    } finally {
      this.editing = false;
      this.render();
    }
  }

  intervalSettings(data) {
    const values = { ...data.intervals, ...this.intervalDraft };
    const interval = (key, label, max) => selectField({
      id: "vrn-" + key, label, value: String(values[key] ?? 1), disabled: this.editing,
      options: Array.from({ length: max }, (_, i) => ({
        value: String(i + 1), label: i ? `Alle ${i + 1} Minuten` : "Jede Minute",
      })),
    });
    const content = interval("before", "Vor Abfahrt", 60)
      + interval("after", "Nach Ankunft (15 Minuten lang)", 15)
      + button({ label: "Intervalle speichern", action: "save-intervals",
        disabled: this.editing || !this.intervalDraft || !data.intervals })
      + (this.intervalMessage ? feedback(this.intervalMessage) : "");
    return section({ id: "vrn-intervals", title: "Automatische Aktualisierung", content });
  }

  chooser() {
    const disabled = !this.ha || this.editing;
    let content = selectField({
      id: "vrn-search-direction", label: "Richtung", value: this.search.direction,
      options: directions, disabled,
    });
    content += field({ id: "vrn-search-date", label: "Fahrplantag", type: "date",
      value: this.search.date, disabled });
    content += field({ id: "vrn-search-time", label: "Ab Uhrzeit", type: "time",
      value: this.search.time, disabled });
    content += button({ label: "Fahrplan laden", action: "timetable",
      disabled: disabled || !this.search.date || !this.search.time });
    if (this.selectionError) content += feedback(this.selectionError, { kind: "error" });
    if (this.timetable?.length === 0) content += emptyState("Keine Verbindungen gefunden.");
    for (const [index, trip] of (this.timetable ?? []).entries()) {
      const saved = this.selections.some((selection) => sameConnection(selection, trip));
      content += row({
        title: `${trip.time} · ${trip.lines.join(" → ")}`,
        description: [trip.arrival && `Ankunft ${trip.arrival}`, saved && "Beobachtet"].filter(Boolean).join(" · "),
        trailing: saved ? "" : iconButton({
          icon: "add", label: "Verbindung beobachten", action: "add-trip",
          disabled, data: { index },
        }),
      });
    }
    return section({ id: "vrn-chooser", title: "Fahrplan und Auswahl", content });
  }

  async loadStats() {
    const request = this.statsRequest = (this.statsRequest ?? 0) + 1;
    try {
      const result = await this.ha.callWS({ type: "call_service", domain: "vrn_schulbahn",
        service: "statistics", service_data: {}, return_response: true });
      if (request !== this.statsRequest) return;
      this.stats = result.response.connections;
      this.statsError = false;
    } catch {
      if (request !== this.statsRequest) return;
      this.statsError = true;
    }
    this.render();
  }

  statisticsView() {
    if (this.statsError) return feedback("Statistik konnte nicht geladen werden.", { kind: "error" });
    if (!this.stats) return loadingState("Statistik wird geladen …");
    if (!this.stats.length) return emptyState("Noch keine Verbindungen ausgewählt.");
    const today = localDate();
    const byDay = new Map();
    const summaries = this.stats.map(({ selection, days }) => {
      const title = [selection.time, selection.lines.join(" → "),
        directions.find(item => item.value === selection.direction)?.label].join(" · ");
      const values = Object.values(days);
      const measured = values.filter(item => Number.isFinite(item.delay));
      for (const [day, item] of Object.entries(days)) {
        const times = [];
        if (Number.isFinite(item.delay)) times.push("Abfahrt " + delayLabel(item.delay));
        if (Number.isFinite(item.arrival_delay)) times.push("Ankunft " + delayLabel(item.arrival_delay));
        const description = item.cancelled ? "Fällt aus" : times.join(" · ") || "Keine Echtzeitmeldung";
        if (!byDay.has(day)) byDay.set(day, []);
        byDay.get(day).push({ title, description });
      }
      return row({ title, description:
        measured.filter(item => item.delay <= 0).length + " von " + measured.length +
        " ohne Verspätung · Ausfälle: " + values.filter(item => item.cancelled).length });
    });
    const dates = [...byDay.keys()].sort().reverse();
    const history = dates.map((day, index) => section({
      id: "vrn-history-" + day, title: (day === today ? "Heute · " : "") + day.split("-").reverse().join("."),
      expanded: index === 0, content: byDay.get(day).sort((a, b) => a.title.localeCompare(b.title))
        .map(item => row(item)).join(""),
    })).join("");
    return (history || emptyState("Noch keine Tagesbeobachtungen.")) +
      section({ id: "vrn-summary", title: "Statistik je Verbindung", expanded: false, content: summaries.join("") });
  }

  render() {
    if (!this.config) return;
    const entity = this.ha?.states[this.config.entity];
    const data = entity?.attributes ?? {};
    const status = entity?.state;
    const labels = {
      idle: "Warte auf den nächsten Abruf.",
      school_free: "Heute ist schulfrei.",
      calendar_error: "Schulkalender nicht verfügbar. Automatischer Abruf pausiert.",
      fetch_error: "VRN-Abruf fehlgeschlagen.",
      unavailable: "VRN-Sensor nicht verfügbar.",
      unknown: "VRN-Sensor noch ohne Daten.",
    };
    const busy = this.pending || status === "refreshing";
    const action = iconButton({
      icon: "refresh", label: "Aktualisieren", action: "refresh", disabled: !this.ha || busy,
    });
    const note = this.actionError || labels[status] || (!entity ? "VRN-Sensor fehlt." : "");
    const choose = iconButton({ icon: "settings", label: "Einstellungen", action: "choose" });
    const { title, route } = this.config;
    let content = route && !this.choosing ? row({ title: route }) : "";
    if (note && (this.selections.length || status !== "idle")) {
      const error = this.actionError || ["fetch_error", "calendar_error", "unavailable"].includes(status);
      content += feedback(note, { kind: error ? "error" : "info" });
    }
    if (busy) content += loadingState("VRN-Daten werden abgerufen …");
    const selectionPanel = this.choosing ? this.intervalSettings(data) + this.chooser() : "";
    if (!this.selections.length) content += emptyState("Wähle die Verbindungen aus, die du beobachten möchtest.");
    const selectionNotice = this.choosing ? content : "";
    if (this.choosing) content = "";
    let returnSection = "";
    for (const direction of directions) {
      let connections = "";
      for (const [index, selection] of this.selections.entries()) {
        if (selection.direction !== direction.value) continue;
        if (this.choosing) {
          connections += row({ title: `${selection.time} ${selection.lines.join(" → ")}`,
            trailing: iconButton({ icon: "close", label: "Verbindung nicht mehr beobachten",
              action: "remove-trip", disabled: this.editing, data: { index } }) });
          continue;
        }
        const group = (data.groups ?? []).filter((item) => sameConnection(selection, item.selection)).at(-1);
        if (group?.selected) connections += journeyRow(group.selected, group.observation);
      }
      if (direction.value === "outbound") content += connections;
      else if (connections || this.choosing) returnSection = section({
        id: "vrn-return", title: returnHeading(title, route), content: connections,
      });
    }
    const journeysButton = `<button type="button" class="edit-button" data-action="journeys"
      aria-label="Fahrten" title="Fahrten" aria-pressed="${!this.showStats && !this.choosing}">
      <ha-icon icon="mdi:train" aria-hidden="true"></ha-icon></button>`;
    const statsButton = iconButton({ icon: "journey-statistics", label: "Verbindungsstatistik",
      action: "statistics", pressed: Boolean(this.showStats), disabled: !this.ha });
    if (this.showStats) {
      content = this.statisticsView();
      returnSection = "";
    }
    const folds = new Map(Array.from(this.shadowRoot.querySelectorAll(".settings-fold"),
      (fold) => [fold.getAttribute("aria-controls"), fold.getAttribute("aria-expanded")]));
    const expanded = folds.get("vrn-departures-content") !== "false";
    this.shadowRoot.innerHTML = `<style>${UI_CSS}${cardCss}</style><ha-card><nav class="vrn-nav" aria-label="Schulbahn">${journeysButton}${statsButton}${choose}${action}</nav>${selectionPanel}${selectionNotice}${section({
      id: "vrn-departures", title: this.showStats ? "Verbindungsstatistik" : this.choosing ? (route || title) : title, content, expanded,
    })}${returnSection}${!this.showStats && !this.choosing ? fetchFooter(data.last_success) : ""}</ha-card>`;
    for (const fold of this.shadowRoot.querySelectorAll(".settings-fold")) {
      const id = fold.getAttribute("aria-controls");
      if (folds.has(id)) {
        fold.setAttribute("aria-expanded", folds.get(id));
        this.shadowRoot.getElementById(id).hidden = folds.get(id) === "false";
      }
    }
  }
}

if (!customElements.get("vrn-schulbahn-card")) {
  customElements.define("vrn-schulbahn-card", VrnSchulbahnCard);
}

const fetchClock = new Intl.DateTimeFormat("de-DE", {
  timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit", second: "2-digit",
});

function fetchFooter(value) {
  return value ? row({ description: "Letzter Abruf " + fetchClock.format(new Date(value)), title: "" }) : "";
}

class VrnEinkCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }
  setConfig({ entity = "sensor.vrn_schulbahn" } = {}) {
    this.entity = entity;
    if (this.ha) this.hass = this.ha;
  }
  set hass(value) {
    this.ha = value;
    const sensor = value.states[this.entity ?? "sensor.vrn_schulbahn"];
    if (this.sensor === sensor && this.data) return;
    this.sensor = sensor;
    const attrs = sensor?.attributes;
    this.data = attrs && { trips: attrs.display_trips ?? [], checked_at: attrs.last_success };
    this.failed = !sensor || ["fetch_error", "unavailable", "calendar_error"].includes(sensor.state);
    this.render();
  }
  connectedCallback() {
    this.render();
    // Update the local visibility window between sensor updates.
    this.timer = setInterval(() => this.render(), 60000);
  }
  disconnectedCallback() {
    clearInterval(this.timer);
  }
  render() {
    const now = Date.now();
    const rows = [];
    for (const t of this.data?.trips ?? []) {
      const dep = Date.parse(t.departure);
      if (now >= Date.parse(t.visible_until ?? t.departure) || dep > now + 7200000) continue;
      const lineCell = `<td class="train" rowspan="2"><b>${escapeHtml(t.lines.join(" → "))}</b></td>`;
      const line = (stop, platform, value, planned, delay, leading = "") => {
        const time = escapeHtml((t.cancelled ? planned : value) ?? "–");
        const late = !t.missing && !t.cancelled && delay > 0;
        const note = t.missing ? "Ohne VRN-Treffer" : t.cancelled ? "fällt aus"
          : late && planned ? "(geplant: " + escapeHtml(planned) + ")" : "";
        return `<tr>${leading}<td class="station">${escapeHtml(stop ?? "–")}</td>
          <td class="platform">Gl. ${escapeHtml(platform ?? "–")}</td><td class="time">${delay != null && !t.cancelled ? "<b>" + time + "</b>" : time}</td>
          <td>${note}</td><td class="delay">${late ? "<b>+ " + escapeHtml(String(delay)) + " Min</b>" : ""}</td></tr>`;
      };
      const departure = line(t.origin_name, t.platform ?? t.planned_platform, formatTime(dep), t.scheduled, t.delay, lineCell);
      const arrival = line(t.destination_name, t.arrival_platform, t.arrival, t.arrival_scheduled, t.arrival_delay);
      const messages = !t.cancelled && !t.missing && (t.delay > 0 || t.arrival_delay > 0) ? t.messages ?? [] : [];
      const reason = messages.length ? '<tr><td></td><td colspan="5">' + escapeHtml(messages.join(" · ")) + '</td></tr>' : "";
      rows.push("<tbody>" + departure + arrival + reason + "</tbody>");
    }
    const status = this.failed ? feedback("VRN-Abruf fehlgeschlagen", { kind: "error" })
      : !this.data ? loadingState("Verbindungen werden geladen …")
      : !rows.length ? emptyState("Keine beobachtete Abfahrt in den nächsten zwei Stunden.") : "";
    const table = rows.length ? '<table aria-label="Beobachtete Verbindungen">' + rows.join("") + '</table>' : "";
    const lastFetch = this.data?.checked_at;
    const footer = lastFetch ? `<footer>Letzter Abruf ${fetchClock.format(new Date(lastFetch))}</footer>` : "";
    this.shadowRoot.innerHTML = `<style>
      :host{display:block;color-scheme:light}
      ha-card{display:block;box-sizing:border-box;padding:12px 16px;background:#fff;color:#000;
        border:0;border-radius:0;box-shadow:none;font:20px/1.2 Arial,sans-serif}
      table{border-collapse:collapse;width:100%;font:inherit;font-variant-numeric:tabular-nums}
      td{vertical-align:top;padding:3px 4px;text-align:start}
      .station{overflow-wrap:anywhere;font-weight:400}
      .train{vertical-align:middle;text-align:center;font-size:26px}
      .time,.platform,.delay{white-space:nowrap}
      .time{font-size:24px}
      tbody tr:first-child .time,.delay{font-weight:700}
      tbody+tbody{border-top:2px solid #000}
      .empty,.hint,.fui-feedback{margin:0;font:700 26px/1.2 Arial,sans-serif;color:#000}
      footer{margin-top:12px;font:700 18px/1.2 Arial,sans-serif;color:#000}
    </style><ha-card>${table}${status}${footer}</ha-card>`;
  }
}
if (!customElements.get("vrn-schulbahn-eink-card")) {
  customElements.define("vrn-schulbahn-eink-card", VrnEinkCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "vrn-schulbahn-eink-card", name: "VRN Schulbahn E-Ink" });
}
