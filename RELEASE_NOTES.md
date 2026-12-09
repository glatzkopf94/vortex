# Vortex 1.9 Beta / 0.3.0-dev43

- HLS-Segmente erhalten je Aufnahmelauf eindeutige Dateinamen. Das verhindert Kollisionen, wenn mehrere Segmente in derselben Sekunde entstehen. Vorhandene DVR-Aufnahmen bleiben lesbar.
- Bei Reolink-UID-Kanälen mit H.264-Passthrough und TS-DVR gleicht der Player die DVR-Uhr und Bewegungsmarkierungen mit der Kamerazeit ab. Drei übereinstimmende Schlüsselbilder bestätigen die Korrektur pro Kanal und Aufnahmelauf. Ohne geeignete Kamerazeit verwendet der Player die HLS-Zeit.
