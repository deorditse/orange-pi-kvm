"""LOCAL UI FIXTURE ONLY. Synthetic API state; actual reviewed Pi web assets.
No application services, credentials, networking, enrollment, video or HID calls.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import hashlib
import json
import threading
import time

ROOT = Path('/Users/dmitrijdeordice/.hermes/profiles/my-projects/cache/scratch/kvm-release-20261219T133345Z/web')
EXPECTED = {'app.js': '0422c9c5a6924034a68cd57e836f903b38889a5452ce7e07d995ff87926c9165', 'index.html': '0cae6170ccda3ee3a707f9882b7df89d7348b873db379659506aef98065f33ba', 'style.css': '6bb1e1727e459cf7280576f0630a50fce5ab537c18a7bdfb6adc18e5eefd8c14'}
for name, digest in EXPECTED.items():
    assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
SCENARIOS = {'wifi', 'update_checking', 'update_offline', 'rollback_failed', 'tailscale', 'verify', 'ready', 'tls_pending', 'tls_failed', 'tls_ready'}
requests = []
verified = set()
continued = set()
checks = set()


def state(scenario):
    wifi = scenario != 'wifi'
    complete = scenario == 'ready' or scenario in verified
    tailscale = scenario in {'verify', 'ready', 'tls_pending', 'tls_failed', 'tls_ready'} or complete
    tls_ready = tailscale and scenario not in {'tls_pending', 'tls_failed'}
    domain = 'orangepizero2w.taila06ad9.ts.net'
    tls = dict(ready=tls_ready, domain=domain, expires_at=int(time.time())+3600,
               phase='failed' if scenario == 'tls_failed' else 'ready' if tls_ready else 'waiting',
               error='issuance_failed' if scenario == 'tls_failed' else None)
    phase = {'update_checking': 'checking', 'update_offline': 'offline', 'rollback_failed': 'rollback_failed'}.get(scenario, 'unchanged')
    resolved = phase == 'unchanged' or scenario in continued
    update = dict(job_id='1' * 32, phase=phase, installed_sha='a' * 40, available_sha='a' * 40,
                  resolved=resolved, can_continue=phase == 'offline', acknowledged=scenario in continued,
                  error='LOCAL UI FIXTURE failure' if phase == 'offline' else None)
    step = ('ready' if complete else 'wifi' if not wifi else 'update' if not resolved else
            'tailscale' if not tailscale else 'verify')
    return dict(hostname='fixture-kvm', onboarding_complete=True,
                setup=dict(complete=complete, step=step, wifi_ready=wifi, tailscale_ready=tailscale, tls_ready=tls_ready, update=update),
                network=dict(mode='client' if wifi else 'setup', state='connected',
                             ssid='LOCAL UI FIXTURE', addresses=['192.168.10.40/24'] if wifi else ['192.168.4.1/24'],
                             mdns_name='fixture-kvm.local', management_url='https://fixture-kvm.local/'),
                tailscale=dict(available=True, connected=tailscale, state='Running' if tailscale else 'NeedsLogin',
                               own_ips=['100.99.0.40'] if tailscale else [], ips=['100.99.0.40'] if tailscale else [],
                               dashboard_url='https://' + domain + '/' if tls_ready else None, tls=tls,
                               dns_name=domain if tailscale else None, device_name='LOCAL UI FIXTURE', tailnet_name='LOCAL UI FIXTURE',
                               login_state='running' if tailscale else 'idle'),
                keyboard=False, mouse=False, managed_computer=False, video=False, video_service=False)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def reply(self, body, status=200, mime='application/json', cookie=None):
        raw = json.dumps(body).encode() if mime == 'application/json' else body
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-UI-Fixture', 'synthetic-state-current-release-candidate-assets')
        if cookie:
            self.send_header('Set-Cookie', 'fixture_scenario=' + cookie + '; Path=/; SameSite=Strict')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_request(self):
        path = urlsplit(self.path).path
        cookies = dict(part.strip().split('=', 1) for part in self.headers.get('Cookie', '').split(';') if '=' in part)
        scenario = cookies.get('fixture_scenario', 'wifi')
        scenario = scenario if scenario in SCENARIOS else 'wifi'
        requests.append({'method': self.command, 'path': path, 'scenario': scenario})
        length = int(self.headers.get('Content-Length', '0'))
        if length:
            self.rfile.read(min(length, 8192))  # Discard; never record form data.
        if path in {'/', '/app.js', '/style.css'}:
            choice = parse_qs(urlsplit(self.path).query).get('scenario', [scenario])[0]
            choice = choice if choice in SCENARIOS else 'wifi'
            asset = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}[path]
            mime = 'text/html' if path == '/' else 'application/javascript' if path.endswith('.js') else 'text/css'
            return self.reply((ROOT / asset).read_bytes(), mime=mime, cookie=choice if path == '/' else None)
        if path == '/__fixture/requests':
            return self.reply(requests)
        if path == '/__fixture/stop':
            self.reply({'fixture_stopping': True})
            threading.Thread(target=server.shutdown, daemon=True).start()
            return
        if path == '/api/auth/session':
            return self.reply(dict(authenticated=True, password_change_required=False, factory_login_available=False,
                                   username='LOCAL-UI-FIXTURE', csrf_token='LOCAL-UI-FIXTURE-NOT-A-CREDENTIAL'))
        if path == '/api/status' or path == '/api/setup/status':
            return self.reply(state(scenario))
        if path == '/api/setup/update/status':
            return self.reply(state(scenario)['setup']['update'])
        if path == '/api/setup/update/check':
            checks.add(scenario)
            return self.reply(state(scenario)['setup']['update'])
        if path == '/api/setup/update/continue':
            if scenario != 'update_offline':
                return self.reply({'detail': 'Fixture continuation denied'}, status=409)
            continued.add(scenario)
            return self.reply(state(scenario)['setup']['update'])
        if path == '/api/network/transaction':
            return self.reply({})
        if path == '/api/network/scan':
            return self.reply({'networks': [{'ssid': 'LOCAL UI FIXTURE', 'signal': 70, 'security': 'WPA2'}]})
        if path == '/api/setup/verify':
            if scenario != 'verify':
                return self.reply({'detail': 'Fixture verification denied'}, status=409)
            verified.add(scenario)
            return self.reply(state(scenario))
        if path == '/api/settings':
            return self.reply(dict(username='LOCAL-UI-FIXTURE',hostname='fixture-kvm',onboarding_complete=True,video=dict(size='1280x720',fps=30,quality=5),tailscale=state(scenario)['tailscale']))
        if path == '/api/updates/status':
            return self.reply({'current_sha': 'a' * 40, 'available_sha': 'a' * 40, 'last_check': 'unchanged'})
        return self.reply({'detail': 'LOCAL UI FIXTURE: unsupported route'}, status=404)

    do_GET = handle_request
    do_POST = handle_request


server = ThreadingHTTPServer(('127.0.0.1', 18766), Handler)
deadline = threading.Timer(900, server.shutdown)
deadline.daemon = True
deadline.start()
print('LOCAL_UI_FIXTURE_READY loopback-only synthetic-state reviewed-assets', flush=True)
try:
    server.serve_forever()
finally:
    deadline.cancel()
    server.server_close()
    print('LOCAL_UI_FIXTURE_STOPPED', flush=True)