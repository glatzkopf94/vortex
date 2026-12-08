# Vortex 1.9 Beta / 0.3.0-dev42

- Unter „Verarbeitung und Steuerung“ lassen sich Kameraereignisse über ONVIF oder Reolink UID aktivieren. Bei bestehenden UID-Kanälen werden die gespeicherten Zugangsdaten verwendet. Die Anmeldung lässt sich im Kanal prüfen.
- Blaue Bewegungsbalken im DVR führen per Klick zur Aufnahme. Zuschauer schalten sie über das Personensymbol ein und aus. Die Zuordnung berücksichtigt HLS-Segmentzeiten und Unterbrechungen.
- Der UID-Empfänger nutzt die Kamerazeit für Videoframes und korrigiert anhaltenden Rückstand der Tonspur nach Empfangslücken. Die Korrektur wirkt auf neue Aufnahmen.
- Bei stabilen kurzen Segmenten kann der UID-Player näher am Livebild starten, auch wenn ein langes Segment im DVR-Fenster liegt.
