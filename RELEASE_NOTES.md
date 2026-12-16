# Vortex 1.9 Beta / 0.3.0-dev44

- Änderungen der globalen DVR-Zurückspulzeit gelten beim Speichern. Vortex startet dafür laufende DVR-Aufnahmen einschließlich aktiver H.264-Ersatzausgaben kurz neu. Gestoppte Kanäle bleiben aus. Ein Containerneustart ist dafür nicht erforderlich.
- Beim Verlängern wächst das Fenster mit den neuen Aufnahmen. Beim Verkürzen können ältere Aufnahmen aus der Playlist fallen und automatisch gelöscht werden.
- Im DVR verwenden die Uhrzeit unter dem Mauszeiger und der Sprung im Player dieselbe Position auf der Zeitleiste.
- Bei neuen HTTP-Netzwerkquellen ist „Eingabe mit nativer Geschwindigkeit lesen“ standardmäßig aus. Bestehende explizite Einstellungen bleiben erhalten. Bei bestehenden HTTP-Livekameras kann die Option bei Bedarf manuell deaktiviert werden.
