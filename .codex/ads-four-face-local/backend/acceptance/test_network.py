"""Actual loopback HTTPS, synthetic media and PostgreSQL ledger contract check."""
import json
import os
from pathlib import Path
import ssl
import threading
from datetime import datetime, timedelta, timezone as dt_timezone
import ipaddress
from urllib.request import Request, urlopen
from wsgiref.simple_server import make_server, WSGIServer, WSGIRequestHandler
from socketserver import ThreadingMixIn
import pytest
from django.core.wsgi import get_wsgi_application
from django.db import connections
from django.utils import timezone
from apps.ads.models import AdDeliveryEvent
from apps.ads.tests.test_four_faces import cube, operator  # noqa: F401
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True
class Quiet(WSGIRequestHandler):
    def log_message(self, *args): pass

@pytest.mark.django_db(transaction=True)
def test_local_https_four_face_snapshot_and_durable_events(cube):
    report = Path(os.environ['FOUR_FACE_REPORT'])
    certroot = Path(os.environ['AD_LAB_ROOT'])
    key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'localhost')])
    now = datetime.now(dt_timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1))
        .not_valid_after(now+timedelta(days=1)).add_extension(x509.SubjectAlternativeName([
            x509.DNSName('localhost'),x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),critical=False)
        .sign(key,hashes.SHA256()))
    (certroot/'tls-key.pem').write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (certroot/'tls-cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    django = get_wsgi_application()
    def app(environ, start):
        path = environ['PATH_INFO']
        if path.startswith('/synthetic/'):
            name = path.split('/')[-1]
            asset = report/'rotation/assets'/name
            if name in ('front.png','right.png','back.png','left.png','fallback.png'):
                data=asset.read_bytes(); start('200 OK',[('Content-Type','image/png'),('Content-Length',str(len(data)))])
                return [data]
        return django(environ,start)
    server=make_server('127.0.0.1',0,app,server_class=Server,handler_class=Quiet)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(certroot/'tls-cert.pem'),str(certroot/'tls-key.pem'))
    server.socket=context.wrap_socket(server.socket,server_side=True)
    origin=f'https://localhost:{server.server_port}'
    cube.image_url=origin+'/synthetic/fallback.png'; cube.destination_url=origin+'/synthetic/destination'
    cube.save()
    for face in cube.faces.all():
        face.image_url=f'{origin}/synthetic/{face.face}.png'; face.save()
    client_context=ssl.create_default_context(cafile=str(certroot/'tls-cert.pem'))
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    trace=[]
    def request(path,payload=None):
        data=json.dumps(payload).encode() if payload is not None else None
        req=Request(origin+path,data=data,headers={'Content-Type':'application/json','X-Device-ID':'synthetic-network-four-face'})
        with urlopen(req,context=client_context,timeout=30) as response:
            raw=response.read(); status=response.status
        value=json.loads(raw) if path.startswith('/api/') else None
        trace.append({'timestamp':timezone.localtime().isoformat(),'path':path,'request':payload,
                      'status':status,'response':value,'bytes':len(raw)})
        return value if value is not None else raw
    try:
        payload={'placement_zone':'feed','tracking_version':2,'ad_type':'three_d',
                 'supports_four_face_3d':True,'content_index':1,'limit':1}
        row=request('/api/v1/ads/decision/',payload)['data']['ads'][0]
        assert row['faces'] == row['tracking']['creative']['faces']
        for name in ('front','right','back','left','fallback'):
            assert request('/synthetic/'+name+'.png').startswith(b'\x89PNG\r\n\x1a\n')
        assert not AdDeliveryEvent.objects.exists()
        event={'ad_id':str(cube.pk),'exposure_id':row['tracking']['exposure_id'],'placement_zone':'feed',
               'tracking_version':2,'event_type':'impression'}
        assert request('/api/v1/ads/event/',event)['data']['recorded'] is True
        assert request('/api/v1/ads/event/',event)['data']['recorded'] is False
        assert request('/api/v1/ads/event/',{**event,'event_type':'viewability','visible_fraction':.5,
            'visible_duration_ms':1000})['data']['recorded'] is True
        assert request('/api/v1/ads/event/',{**event,'event_type':'click'})['data']['recorded'] is True
        cube.refresh_from_db()
        assert cube.impression_count == cube.verified_impression_count == cube.click_count == 1
        assert AdDeliveryEvent.objects.filter(exposure_id=event['exposure_id']).count() == 3
        (report/'isolated-https-trace.json').write_text(json.dumps({'origin':origin,'trace':trace,
            'ad_id':str(cube.pk),'exposure_id':event['exposure_id'],'ledger_events':3,
            'client':'Python HTTPS with explicit local test CA; not native APK',
            'production_requests':0,'external_media_requests':0},indent=2))
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)
        connections.close_all()
