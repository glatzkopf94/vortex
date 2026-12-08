"""Small ONVIF PullPoint client for directly reachable cameras."""
import base64
import hashlib
import http.client
import os
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

EVENT = 'http://www.onvif.org/ver10/events/wsdl'
DEVICE = 'http://www.onvif.org/ver10/device/wsdl'
WSN = 'http://docs.oasis-open.org/wsn/b-2'
WSSE = 'http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd'
WSU = WSSE.replace('secext', 'utility')
PROFILE = 'http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0'
SOAPSEC = PROFILE.replace('username-token-profile','soap-message-security')


class Camera:
    def __init__(self, address, user, password):
        self.address = urlsplit(address)
        self.user, self.password = user, password
        self.refs = ''

    def call(self, url, action, body, refs=''):
        dest = urlsplit(url)
        if dest.hostname != self.address.hostname or dest.scheme != self.address.scheme or dest.username:
            raise ValueError('Abweichender ONVIF-Endpunkt')
        nonce = os.urandom(18)
        stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        digest = base64.b64encode(hashlib.sha1(nonce + stamp.encode() + self.password.encode()).digest()).decode()
        xml = f"""<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:a="http://www.w3.org/2005/08/addressing" xmlns:e="{EVENT}" xmlns:d="{DEVICE}" xmlns:w="{WSSE}" xmlns:u="{WSU}">
        <s:Header><a:Action>{action}</a:Action><a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID><a:To>{escape(url)}</a:To>{refs}
        <w:Security><w:UsernameToken><w:Username>{escape(self.user)}</w:Username><w:Password Type="{PROFILE}#PasswordDigest">{digest}</w:Password><w:Nonce EncodingType="{SOAPSEC}#Base64Binary">{base64.b64encode(nonce).decode()}</w:Nonce><u:Created>{stamp}</u:Created></w:UsernameToken></w:Security></s:Header><s:Body>{body}</s:Body></s:Envelope>"""
        cls = http.client.HTTPSConnection if dest.scheme == 'https' else http.client.HTTPConnection
        conn = cls(dest.hostname, dest.port, timeout=9)
        try:
            path = dest.path + ('?' + dest.query if dest.query else '')
            conn.request('POST', path, xml.encode(), {'Content-Type':f'application/soap+xml; charset=utf-8; action="{action}"'})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f'ONVIF HTTP {response.status}')
            root = ET.fromstring(response.read(1024*1024))
            if root.find('.//{*}Fault') is not None:
                raise ValueError('ONVIF SOAP-Fehler')
            return root
        finally:
            conn.close()

    def subscribe(self):
        cap = self.call(self.address.geturl(), DEVICE+'/GetCapabilities', '<d:GetCapabilities><d:Category>Events</d:Category></d:GetCapabilities>')
        service = cap.findtext('.//{*}Events/{*}XAddr')
        if not service:
            raise ValueError('Kein ONVIF-Ereignisdienst')
        result = self.call(service, EVENT+'/EventPortType/CreatePullPointSubscriptionRequest','<e:CreatePullPointSubscription/>')
        self.url = result.findtext('.//{*}SubscriptionReference/{*}Address')
        if not self.url:
            raise ValueError('Kein ONVIF-PullPoint')
        params = result.findall('.//{*}SubscriptionReference/{*}ReferenceParameters/*')
        for p in params:
            p.set('{http://www.w3.org/2005/08/addressing}IsReferenceParameter','true')
        self.refs = ''.join(ET.tostring(p,encoding='unicode') for p in params)

    def sync(self):
        self.call(self.url, EVENT+'/PullPointSubscription/SetSynchronizationPointRequest','<e:SetSynchronizationPoint/>', self.refs)

    def pull(self):
        root = self.call(self.url, EVENT+'/PullPointSubscription/PullMessagesRequest','<e:PullMessages><e:Timeout>PT3S</e:Timeout><e:MessageLimit>100</e:MessageLimit></e:PullMessages>', self.refs)
        return parse_events(root)


def parse_events(root):
    for notice in root.findall('.//{*}NotificationMessage'):
        topic = (notice.findtext('{*}Topic') or '').split('/')[-1].split(':')[-1]
        if topic not in ('Motion','MotionAlarm','CellMotionDetector'):
            continue
        msg = notice.find('.//{*}Message[@UtcTime]')
        if msg is None:
            continue
        for item in msg.findall('{*}Data/{*}SimpleItem'):
            value = item.get('Value','').lower()
            if item.get('Name') in ('State','IsMotion','LogicalState') and value in ('true','false','1','0'):
                try:
                    ts = datetime.fromisoformat(msg.get('UtcTime').replace('Z','+00:00')).timestamp()
                except ValueError:
                    ts = time.time()
                yield ts, value in ('true','1')
