"""One private Baichuan event session, independent of the video source."""
import os
import select
import subprocess
from pathlib import Path

MESSAGES = {
    'CONNECT':'Kamera über UID nicht erreichbar',
    'LOGIN_TIMEOUT':'Zeitüberschreitung bei der Kamera-Anmeldung',
    'LOGIN_FAILED':'UID-Anmeldung fehlgeschlagen · Benutzer und Passwort prüfen',
    'SUBSCRIBE':'Kamera hat das Bewegungsabonnement nicht bestätigt',
    'LOST':'UID-Verbindung unterbrochen',
    'CLOCK':'Serverzeit ungültig',
}


class UIDCamera:
    def __init__(self, uid, user, password):
        self.credentials = ('\n'.join((uid,user,password))+'\n').encode()
        self.process = None
        self.status = 'Suche per Reolink UID'

    def subscribe(self):
        self.close()
        self.status = 'Suche per Reolink UID'
        self.buffer = b''
        self.process = subprocess.Popen([str(Path(__file__).with_name('uid_motion'))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ,'VORTEX_ACK_PROFILE':'dynamic'})
        self.process.stdin.write(self.credentials)
        self.process.stdin.close()

    def sync(self):
        # The native subscriber checks session liveness every 15 seconds.
        pass

    def pull(self):
        stream = self.process.stdout
        if not select.select([stream],[],[],1)[0]:
            return []
        chunk = os.read(stream.fileno(),8192)
        if not chunk:
            raise ValueError('UID-Empfänger beendet')
        lines = (self.buffer+chunk).split(b'\n')
        self.buffer = lines.pop()
        events = []
        for raw in lines:
            line = raw.decode('ascii')
            if line=='LOGIN':
                self.status='UID gefunden · Anmeldung läuft'
            elif line=='READY':
                self.status='UID verbunden · Bewegungsereignisse abonniert'
            elif line.startswith(('START ','STOP ')):
                state,stamp=line.split()
                events.append((float(stamp),state=='START'))
            elif line.startswith('ERROR '):
                raise ValueError(MESSAGES.get(line[6:],'UID-Empfänger meldet einen Fehler'))
        return events

    def close(self):
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process.stdout.close()
            self.process=None
