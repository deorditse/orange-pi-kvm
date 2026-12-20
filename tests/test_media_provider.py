"""Native disposable HTTP fixtures; no live provider/capture or credentials."""
import asyncio
import base64
import json
import unittest
from opikvm import media_provider as mp

ID = '11111111-1111-4111-8111-111111111111'
SECRET = '22222222-2222-4222-8222-222222222222'
SDP = 'v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n'

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_raw_header_controls_cannot_be_normalized_into_success(self):
        body = b'{"status":"ok"}'
        framing = b'Content-Type: application/json\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n'
        invalid = [framing + b'X-Ignored: before' + bytes([value]) + b'after\r\n'
                   for value in list(range(9)) + list(range(10,32)) + [127]]
        invalid.append(b'Content-Type: application/json\r\nContent-Length: \x0b' + str(len(body)).encode() + b'\x0c\r\n')
        for headers in invalid:
            self.raw_response = b'HTTP/1.1 200 OK\r\n' + headers + b'\r\n' + body
            with self.subTest(headers=headers), self.assertRaises(mp.ProviderError):
                await self.provider.kick(ID)
        for status in (b'HTTP/1.1 200 ', b'HTTP/1.1 200 \tOK'):
            self.raw_response = (status + b'\r\nContent-Type:\tapplication/json \t\r\nContent-Length:\t' +
                                 str(len(body)).encode() + b' \t\r\nX-Ignored:\tvalid \t\r\n\r\n' + body)
            self.assertTrue(await self.provider.kick(ID), 'Permitted HTTP OWS must remain valid')

    async def test_malformed_status_cannot_confirm_revocation_or_absence(self):
        body = b'{"status":"ok"}'
        for line in (b'HTTP/1.1 2000 OK', b'HTTP/1.1 200OK', b'HTTP/1.1 200',
                     b'HTTP/1.1 200\x00OK', b'HTTP/1.1 200 OK\x7f',
                     b'HTTP/1.1 200 OK\x01', b'HTTP/1.1 4040 Not Found',
                     b'HTTP/1.1 404Not Found', b'HTTP/1.1 404\x00Not Found'):
            self.raw_response = (line + b'\r\nContent-Type: application/json\r\nContent-Length: ' +
                                 str(len(body)).encode() + b'\r\n\r\n' + body)
            with self.subTest(status=line), self.assertRaises(mp.ProviderError):
                if b'404' in line:
                    await self.provider.get(ID)
                else:
                    await self.provider.kick(ID)

    async def asyncSetUp(self):
        self.requests = []
        self.status = 201
        self.headers = {'Content-Type':'application/sdp', 'ID':ID,
                        'Location':'/video/whep/' + SECRET}
        self.body = SDP.encode()
        self.delay = 0
        self.chunked = False
        self.raw_response = None
        self.wait_eof = False
        self.client_closed = asyncio.Event()
        self.disconnected = asyncio.Event()
        self.tasks = set()
        async def handler(reader, writer):
            task = asyncio.current_task()
            self.tasks.add(task)
            try:
                head = await reader.readuntil(b'\r\n\r\n')
                lines = head.decode().split('\r\n')
                headers = dict(line.split(': ', 1) for line in lines[1:] if line)
                data = await reader.readexactly(int(headers.get('Content-Length', 0)))
                self.requests.append((lines[0], headers, data))
                if self.wait_eof:
                    await reader.read()
                    self.client_closed.set()
                    return
                await asyncio.sleep(self.delay)
                body = self.body
                response = ('HTTP/1.1 %d fixture\r\n' % self.status +
                    ''.join('%s: %s\r\n' % pair for pair in self.headers.items()) +
                    (('Transfer-Encoding: chunked\r\n' if self.chunked else 'Content-Length: %d\r\n' % len(body)) + 'Connection: close\r\n\r\n')).encode()
                writer.write(self.raw_response if self.raw_response is not None else response + ((b'%x\r\n' % len(body) + body + b'\r\n0\r\n\r\n') if self.chunked else body))
                await writer.drain()
            except (ConnectionError, asyncio.IncompleteReadError):
                pass
            finally:
                writer.close()
                await writer.wait_closed()
                self.tasks.discard(task)
                self.disconnected.set()
        self.server = await asyncio.start_server(handler, '127.0.0.1', 0)
        self.origin = 'http://127.0.0.1:%d' % self.server.sockets[0].getsockname()[1]
        self.provider = mp.MediaMTXProvider(self.origin, self.origin,
            username='fixture', password='fixture-password', timeout=1.0)

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertFalse(self.server.is_serving())

    async def test_offer_uses_fixed_path_headers_and_opaque_location(self):
        result = await self.provider.offer(SDP)
        self.assertEqual(result.answer, SDP)
        self.assertEqual(result.control_id, ID)
        self.assertNotIn(SECRET, repr(result))
        self.assertNotIn(SECRET, repr(result.location))
        self.assertNotIn('fixture-password', repr(self.provider))
        line, headers, body = self.requests[0]
        self.assertEqual(line, 'POST /video/whep HTTP/1.1')
        self.assertEqual(headers['Authorization'], 'Basic ' + base64.b64encode(b'fixture:fixture-password').decode())
        self.assertEqual(headers['Content-Type'], 'application/sdp')
        self.assertEqual(body, SDP.encode())

    async def test_patch_delete_owned_location_and_missing_semantics(self):
        result = await self.provider.offer(SDP)
        self.status, self.body, self.headers = 204, b'', {}
        await self.provider.patch(result.location, 'a=ice-ufrag:fixture\r\n')
        self.assertEqual(self.requests[-1][0], 'PATCH /video/whep/' + SECRET + ' HTTP/1.1')
        self.assertEqual(self.requests[-1][1]['Content-Type'], 'application/trickle-ice-sdpfrag')
        self.assertEqual(self.requests[-1][1]['If-Match'], '*')
        self.status = 401
        with self.assertRaises(mp.ProviderError):
            await self.provider.delete(result.location)
        self.status = 200
        self.assertTrue(await self.provider.delete(result.location))
        # Owned tombstone can safely retry DELETE without treating a timeout as closed.
        self.status = 404
        self.assertFalse(await self.provider.delete(result.location))
        before = len(self.requests)
        for invalid in ('http://foreign/video/whep/' + SECRET, '/video/whep/' + SECRET,
                        mp.OwnedLocation()):
            with self.assertRaises(ValueError):
                await self.provider.delete(invalid)
        self.assertEqual(len(self.requests), before)

    async def test_control_get_list_kick_real_paths_and_absence(self):
        item = {'id':ID, 'created':'2026-12-14T13:42:06Z', 'path':'video',
                'peerConnectionEstablished':True, 'state':'read',
                'localCandidate':'host/udp/100.88.127.40/18189',
                'remoteCandidate':'prflx/udp/100.119.81.83/62385',
                'query':'opaque-publish-secret'}
        self.status, self.headers = 200, {'Content-Type':'application/json; charset=utf-8'}
        self.body = json.dumps(item).encode()
        session = await self.provider.get(ID)
        self.assertEqual(session.control_id, ID)
        self.assertEqual(session.remote_candidate, item['remoteCandidate'])
        self.assertNotIn('opaque-publish-secret', repr(session))
        self.assertEqual(self.requests[-1][0], 'GET /v3/webrtc/sessions/get/' + ID + ' HTTP/1.1')
        self.body = json.dumps({'itemCount':1, 'pageCount':1, 'items':[item]}).encode()
        page = await self.provider.list()
        self.assertEqual(page.items, (session,))
        self.assertEqual(page.item_count, 1)
        self.assertEqual(self.requests[-1][0], 'GET /v3/webrtc/sessions/list?page=0&itemsPerPage=100 HTTP/1.1')
        self.body = b'{"status":"ok"}'
        self.assertTrue(await self.provider.kick(ID))
        self.assertEqual(self.requests[-1][0], 'POST /v3/webrtc/sessions/kick/' + ID + ' HTTP/1.1')
        self.status = 404
        self.assertIsNone(await self.provider.get(ID))
        self.assertFalse(await self.provider.kick(ID))
        self.status = 401
        for call in (self.provider.get(ID), self.provider.kick(ID), self.provider.list()):
            with self.assertRaises(mp.ProviderError) as caught:
                await call
            self.assertEqual(caught.exception.status, 401)
        before = len(self.requests)
        with self.assertRaises(ValueError):
            await self.provider.kick(ID + '/../../config')
        self.assertEqual(len(self.requests), before)

    async def test_chunked_control_response_is_bounded_and_decoded(self):
        self.status, self.headers = 200, {'Content-Type':'application/json'}
        self.body = b'{"itemCount":0,"pageCount":0,"items":[]}'
        self.chunked = True
        result = await self.provider.list()
        self.assertEqual(result.items, ())

    async def test_parallel_requests_are_bounded_without_unbounded_queue(self):
        self.provider = mp.MediaMTXProvider(self.origin, self.origin, username='fixture', password='fixture-password', timeout=1.5)
        self.delay = 0.05
        results = await asyncio.gather(*(self.provider.offer(SDP) for _ in range(9)), return_exceptions=True)
        failures = [r for r in results if isinstance(r, mp.ProviderError)]
        self.assertEqual(len(failures), 1)
        self.assertEqual(len(self.requests), 8)

    async def test_invalid_sdp_controls_rejected_before_io(self):
        for invalid in (SDP + 'a=x\x01y\r\n', SDP.replace('\r\n', '\n'),
                        SDP + 'a=x\ry\r\n', SDP + 'x' * 65536, 'v=0\r\n'):
            with self.subTest(value_length=len(invalid)):
                with self.assertRaises(ValueError):
                    await self.provider.offer(invalid)
        self.assertEqual(self.requests, [])

    async def test_control_rejects_mistyped_counter_not_just_required_fields(self):
        item = {'id':ID, 'path':'video', 'peerConnectionEstablished':True,
                'state':'read', 'localCandidate':'', 'remoteCandidate':'',
                'inboundBytes':True}
        self.status, self.headers, self.body = 200, {'Content-Type':'application/json'}, json.dumps(item).encode()
        with self.assertRaises(mp.ProviderError):
            await self.provider.get(ID)

    async def test_retained_location_handles_have_a_fixed_capacity(self):
        import gc
        retained = [await self.provider.offer(SDP) for _ in range(128)]
        with self.assertRaises(mp.ProviderError):
            await self.provider.offer(SDP)
        retained.clear()
        gc.collect()
        await self.provider.offer(SDP)

    async def test_origins_credentials_and_timeout_validation(self):
        bad = ('http://localhost:80', 'https://127.0.0.1:80', 'http://127.0.0.2:80',
               'http://192.168.0.1:80', 'http://127.0.0.1:80/', 'http://127.0.0.1:80?x',
               'http://127.0.0.1:80#x', 'http://user:pass@127.0.0.1:80',
               'http://127.0.0.1:0', 'http://127.0.0.1:65536', 'http://127.0.0.1',
               'http://127.0.0.1:00080', 'http://[::ffff:127.0.0.1]:80', None)
        for origin in bad:
            with self.subTest(origin=origin):
                with self.assertRaises(ValueError):
                    mp.MediaMTXProvider(origin, self.origin, username='x', password='y')
                with self.assertRaises(ValueError):
                    mp.MediaMTXProvider(self.origin, origin, username='x', password='y')
        mp.MediaMTXProvider('http://[::1]:8080', self.origin, username='x', password='y')
        for timeout in (True, 0, -1, 3, float('nan'), float('inf'), '1'):
            with self.assertRaises(ValueError):
                mp.MediaMTXProvider(self.origin, self.origin, username='x', password='y', timeout=timeout)
        for user, password in (('', 'x'), ('x:y', 'z'), ('x\r\n', 'y'), ('x', 'y\x00'), ('x', 'z'*257)):
            with self.assertRaises(ValueError):
                mp.MediaMTXProvider(self.origin, self.origin, username=user, password=password)

    async def test_redirect_never_followed_and_error_never_echoes_upstream(self):
        self.status = 307
        self.headers['Location'] = self.origin + '/secret-destination'
        self.body = b'fixture-password secret-destination'
        with self.assertRaises(mp.ProviderError) as caught:
            await self.provider.offer(SDP)
        self.assertEqual(caught.exception.status, 307)
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('secret-destination', str(caught.exception))
        self.assertNotIn('fixture-password', repr(caught.exception))

    async def test_foreign_or_malformed_locations_are_not_forwarded(self):
        for location in ('https://foreign/video/whep/' + SECRET,
                         self.origin + '/video/whep/' + SECRET,
                         '//foreign/video/whep/' + SECRET, '/other/whep/' + SECRET,
                         '/video/whep/' + SECRET + '?x', '/video/whep/../' + SECRET,
                         '/video/whep/%32' + SECRET[1:], '/video/whep/not-a-uuid'):
            self.headers['Location'] = location
            with self.subTest(location=location):
                with self.assertRaises(mp.ProviderError) as caught:
                    await self.provider.offer(SDP)
                self.assertEqual(caught.exception.control_id, ID)
                self.assertNotIn(SECRET, repr(caught.exception))
        self.assertTrue(all(req[0] == 'POST /video/whep HTTP/1.1' for req in self.requests))

    async def test_answer_header_and_body_validation(self):
        baseline = dict(self.headers)
        for header, value in (('ID', 'not-uuid'), ('Content-Type', 'text/html'),
                              ('ID', 'AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA'), ('Location', '')):
            if header == 'ID' and value == ID:
                continue
            self.headers = dict(baseline, **{header:value})
            with self.assertRaises(mp.ProviderError):
                await self.provider.offer(SDP)
        self.headers = baseline
        for body in (b'not sdp', b'\xff', SDP.encode() + b'x' * 65536):
            self.body = body
            with self.assertRaises(mp.ProviderError):
                await self.provider.offer(SDP)

    async def test_oversize_and_malformed_http_are_closed(self):
        for response in (
                b'HTTP/1.1 201 OK\r\nContent-Length: 262145\r\n\r\n',
                b'HTTP/1.1 201 OK\r\nX-Large: ' + b'x' * 16384 + b'\r\n\r\n',
                b'HTTP/1.1 201 OK\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx',
                b'HTTP/1.1 201 OK\r\nContent-Length: 3\r\n\r\nx',
                b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n',
                b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n40001\r\n',
                b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nxyz\r\n',
                b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\nX: y\r\n\r\n',
                b'not-http\r\n\r\n'):
            self.raw_response = response
            with self.subTest(response_prefix=response[:40]):
                with self.assertRaises(mp.ProviderError):
                    await self.provider.offer(SDP)

    async def test_timeout_and_cancellation_close_actual_socket(self):
        self.provider = mp.MediaMTXProvider(self.origin, self.origin, username='fixture', password='fixture-password', timeout=0.1)
        self.wait_eof = True
        with self.assertRaises(mp.ProviderError):
            await self.provider.offer(SDP)
        await asyncio.wait_for(self.client_closed.wait(), 1)
        self.client_closed.clear()
        task = asyncio.create_task(self.provider.offer(SDP))
        for _ in range(100):
            if len(self.requests) == 2:
                break
            await asyncio.sleep(0.005)
        self.assertEqual(len(self.requests), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(self.client_closed.wait(), 1)
        self.assertEqual(self.provider._inflight, 0)

    async def test_delayed_response_times_out_without_blocking_event_loop(self):
        self.provider = mp.MediaMTXProvider(self.origin, self.origin, username='fixture', password='fixture-password', timeout=0.1)
        self.delay = 0.4
        ticks = []
        async def ticker():
            for _ in range(3):
                await asyncio.sleep(0.01)
                ticks.append(True)
        _, failure = await asyncio.gather(ticker(), self.provider.offer(SDP), return_exceptions=True)
        self.assertIsInstance(failure, mp.ProviderError)
        self.assertEqual(len(ticks), 3)

    async def test_no_environment_proxy_and_no_cross_adapter_handles(self):
        from unittest.mock import patch
        with patch.dict('os.environ', {'HTTP_PROXY':'http://127.0.0.1:1',
                                     'http_proxy':'http://127.0.0.1:1', 'ALL_PROXY':'http://127.0.0.1:1'}):
            result = await self.provider.offer(SDP)
        other = mp.MediaMTXProvider(self.origin, self.origin, username='x', password='y')
        before = len(self.requests)
        with self.assertRaises(ValueError):
            await other.patch(result.location, 'a=ice-ufrag:x\r\n')
        self.assertEqual(len(self.requests), before)

    async def test_control_rejects_malformed_and_inconsistent_pages(self):
        self.status, self.headers = 200, {'Content-Type':'application/json'}
        for body in (b'not-json', b'{"itemCount":0,"itemCount":0,"pageCount":0,"items":[]}',
                     b'{"itemCount":1,"pageCount":1,"items":[]}',
                     b'{"itemCount":0,"pageCount":1,"items":[]}',
                     b'{"itemCount":true,"pageCount":0,"items":[]}',
                     b'{"itemCount":0,"pageCount":0,"items":[],"unknown":1}',
                     b'{"itemCount":NaN,"pageCount":0,"items":[]}'):
            self.body = body
            with self.assertRaises(mp.ProviderError):
                await self.provider.list()
        for page, size in ((-1, 1), (0, 0), (0, 101), (True, 1), (10001, 1)):
            with self.assertRaises(ValueError):
                await self.provider.list(page=page, items_per_page=size)

    async def test_patch_and_delete_failure_are_not_closed(self):
        result = await self.provider.offer(SDP)
        self.status = 404
        with self.assertRaises(mp.ProviderError) as caught:
            await self.provider.patch(result.location, 'a=ice-ufrag:x\r\n')
        self.assertEqual(caught.exception.status, 404)
        self.status = 400
        with self.assertRaises(mp.ProviderError):
            await self.provider.patch(result.location, 'a=ice-ufrag:x\r\n')
        self.status = 500
        with self.assertRaises(mp.ProviderError):
            await self.provider.delete(result.location)

    async def test_invalid_fragment_controls_rejected_before_io(self):
        result = await self.provider.offer(SDP)
        self.status, self.body, self.headers = 204, b'', {}
        before = len(self.requests)
        for invalid in ('', 'a=ice-ufrag:x\x01y\r\n', 'a=ice-ufrag:x\n',
                        'a=ice-ufrag:' + 'x'*5000 + '\r\n', 'x'*65537, 'é'):
            with self.assertRaises(ValueError):
                await self.provider.patch(result.location, invalid)
        self.assertEqual(len(self.requests), before)

    async def test_control_huge_jitter_is_safe_provider_error(self):
        item = {'id':ID, 'path':'video', 'peerConnectionEstablished':True,
                'state':'read', 'localCandidate':'', 'remoteCandidate':'',
                'inboundRTPPacketsJitter':10**400}
        self.status, self.headers, self.body = 200, {'Content-Type':'application/json'}, json.dumps(item).encode()
        with self.assertRaises(mp.ProviderError):
            await self.provider.get(ID)

    async def test_trusted_server_prflx_observation_and_typed_byte_counters(self):
        item = {'id':ID, 'path':'video', 'peerConnectionEstablished':True,
                'state':'read', 'localCandidate':'host/udp/100.88.127.40/18189',
                'remoteCandidate':'prflx/udp/100.119.81.83/62385',
                'bytesSent':5274821, 'bytesReceived':35377,
                'outboundBytes':5274821, 'inboundBytes':35377}
        self.status, self.headers = 200, {'Content-Type':'application/json'}
        self.body = json.dumps(item).encode()
        first = await self.provider.get(ID)
        self.assertTrue(first.established)
        self.assertEqual(first.local_candidate, item['localCandidate'])
        self.assertEqual(first.remote_candidate, item['remoteCandidate'])
        self.assertEqual(first.bytes_sent, 5274821)
        self.assertEqual(first.outbound_bytes, 5274821)
        self.assertEqual(first.bytes_received, 35377)
        self.assertEqual(first.inbound_bytes, 35377)
        item['bytesSent'] = item['outboundBytes'] = 5417343
        self.body = json.dumps(item).encode()
        second = await self.provider.get(ID)
        self.assertGreater(second.bytes_sent, first.bytes_sent)
        # Adapter reports observations only, never manufactures directness authority.
        self.assertFalse(hasattr(second, 'direct_confirmed'))
