# VRN Schulbahn für Home Assistant

Lovelace-Karte und serverseitige Integration zur Überwachung ausgewählter VRN-Verbindungen in beiden Richtungen.
Die Karte zeigt Sollzeit, Echtzeitprognose, Verspätung, Gleis und vom VRN
mitgelieferte Verbindungswarnungen. Ein expliziter Ausfall wird als solcher
markiert. Bei einem
Abruffehler bleiben vorherige Ergebnisse mit ihrem Zeitstempel sichtbar.

## Installation

1. Öffne **HACS → ⋮ → Benutzerdefinierte Repositorys**. Füge
   `https://github.com/v9h45n47mh-lab/vrn-schulbahn` mit der Kategorie
   **Integration** hinzu und lade **VRN Schulbahn** herunter.
2. Ergänze den Abschnitt **Integration** unten in deiner `configuration.yaml`.
   Setze deine VRN-Haltestellen-IDs und die vorhandenen Kalender-Entitäten ein.
   Verwende Kalender, die ausschließlich schulfreie Tage enthalten.
3. Starte Home Assistant neu.
4. Lade das Home-Assistant-Frontend neu und füge die Dashboard-Karte mit der
   unten stehenden Konfiguration hinzu.

Die Integration bindet das JavaScript-Modul der Karte beim Start automatisch
ein. Wenn du die Karte in einer älteren Version als Dashboard-Ressource
eingetragen hast, kannst du diesen Eintrag nach dem Update entfernen.

### Integration

```yaml
vrn_schulbahn:
  origin: "START_HALTESTELLEN_ID"
  destination: "ZIEL_HALTESTELLEN_ID"
  school_free_calendars:
    - calendar.schulferien_und_feiertage
    - calendar.schulfrei
```

### Dashboardkarte

```yaml
type: custom:vrn-schulbahn-card
title: S-Bahn zur Schule
route: Startbahnhof → Zielbahnhof
```

### Verbindungen auswählen

Öffne über das Zahnrad **Fahrplan und Auswahl**. Wähle die Richtung und
einen repräsentativen Fahrplantag. **Fahrplan laden** zeigt die Verbindungen
für zwei Stunden ab der eingegebenen Uhrzeit. Mit dem Plus speicherst du
eine Fahrt anhand von Richtung, Linienfolge und planmäßiger Abfahrtszeit.
Die Auswahl gilt wiederkehrend an Schultagen und lässt sich über das
Entfernen-Symbol jederzeit ändern. Die Rückfahrt verwendet Start und Ziel
in umgekehrter Reihenfolge.

Unter **Zahnrad → Automatische Aktualisierung** stellst du die Intervalle vor der geplanten Abfahrt (1–60 Minuten) und nach der Ankunft (1–15 Minuten) ein. Standard ist jeweils eine Minute. Nach 15 Minuten wechselt die Anzeige zum Folgetag. Bei 15 Minuten Intervall erfolgt nach der Ankunft direkt dieser Wechsel.

Jeder Abruf aktualisiert alle beobachteten Verbindungen beider Karten. Bei Überschneidungen gilt das kürzeste aktive Intervall. Ankunftsprüfung und Tageswechsel bleiben unabhängig davon erhalten.

Für Hinfahrten vor 12:00 Uhr beginnt der automatische Abruf 60 Minuten vor der Soll-Abfahrt, für alle anderen Fahrten 30 Minuten vorher.
Er erfolgt auch während der Fahrt minütlich bis zur Ankunft. Die aktuelle
VRN-Ankunftsprognose bestimmt das Ende, ersatzweise die planmäßige Ankunft. Schulfreie Tage werden laut den konfigurierten
Kalendern übersprungen. Das Rundpfeil-Symbol ruft die Auswahl für heute
manuell ab.

Der Tab mit Zug-Symbol zeigt die gespeicherten Fahrten.
Die lokale Historie wächst ab Installation dieser Version. Abfahrts- und Ankunftsverspätungen werden
separat ausgewiesen.

Datenquelle ist der [VRN Open Service](https://opendata.vrn.de/datasets/open-service-rapidjson-schnittstelle).
Verfügbarkeit der Prognosen und Meldungen hängt von den VRN-Daten ab.

Über das Balkendiagramm links neben den Einstellungen öffnet sich die Verbindungsstatistik. Für jede ausgewählte Fahrt sammelt Home Assistant pro Verkehrstag den letzten gemeldeten VRN-Wert. Die Tageshistorie zeigt Abfahrts- und, sofern verfügbar, Ankunftsabweichung sowie Ausfälle. Der Anteil ohne Verspätung bezieht sich auf Abfahrten mit Echtzeitwert. Die Aufzeichnung beginnt mit der Installation des Updates.

### E-Ink-Karte

Die zweite Dashboard-Karte verwendet denselben Sensor und dieselben automatischen und manuellen VRN-Abrufe wie die normale Karte.
Sie zeigt nur beobachtete Verbindungen der nächsten zwei Stunden. Pro Verbindung zeigt sie Abfahrt und Ankunft mit Gleis, Linie und Uhrzeit.
Bei fehlender Echtzeitprognose erscheint die Fahrplanzeit.

```yaml
type: custom:vrn-schulbahn-eink-card
```
