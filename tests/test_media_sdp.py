"""Synthetic values, real Chrome offer shape narrowed to its H264 PT108.
The saved broad browser offer also contained VP8/VP9/H265/FEC and is NOT
accepted here: caller must request a single compatible H264 codec first.
No API or live-media fixture is simulated by these parser unit tests.
"""
import unittest
from opikvm import media_sdp

PEER = "100.88.127.41"
UF = "abcdEF12"
PWD = "abcdefghijklmnopqrstuvwx"
FP = ":".join(["AB"] * 32)
CAND = "a=candidate:1234 1 udp 2113937151 100.88.127.41 54321 typ host generation 0 network-cost 999"
OFFER = "\r\n".join([
    "v=0", "o=- 123456789 2 IN IP4 127.0.0.1", "s=-", "t=0 0",
    "a=group:BUNDLE 0", "a=extmap-allow-mixed", "a=msid-semantic: WMS",
    "m=video 9 UDP/TLS/RTP/SAVPF 108", "c=IN IP4 0.0.0.0",
    "a=rtcp:9 IN IP4 0.0.0.0", CAND,
    "a=ice-ufrag:" + UF, "a=ice-pwd:" + PWD, "a=ice-options:trickle",
    "a=fingerprint:sha-256 " + FP, "a=setup:actpass", "a=mid:0",
    "a=extmap:9 urn:ietf:params:rtp-hdrext:sdes:mid",
    "a=recvonly", "a=rtcp-mux", "a=rtcp-rsize", "a=rtcp-xr:rcvr-rtt=all",
    "a=rtpmap:108 H264/90000", "a=rtcp-fb:108 goog-remb",
    "a=rtcp-fb:108 transport-cc", "a=rtcp-fb:108 ccm fir",
    "a=rtcp-fb:108 nack", "a=rtcp-fb:108 nack pli",
    "a=fmtp:108 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42e01f", ""])

class OfferTests(unittest.TestCase):
    def test_single_browser_h264_offer(self):
        result = media_sdp.validate_offer(OFFER, expected_peer_ipv4=PEER)
        self.assertEqual(result.binding.mid, "0")
        self.assertEqual(result.binding.payload_type, 108)
        self.assertEqual(result.forwarded_candidates, 1)
        self.assertEqual(result.stripped_candidates, 0)
        self.assertTrue(result.requires_backend_confirmation)
        self.assertIn(CAND, result.sdp)
        self.assertNotIn(UF, repr(result))
        self.assertNotIn(PWD, repr(result.binding))
        self.assertNotIn(FP, repr(result))

    def reject(self, value, peer=PEER):
        with self.assertRaises(media_sdp.SDPValidationError) as caught:
            media_sdp.validate_offer(value, expected_peer_ipv4=peer)
        self.assertEqual(str(caught.exception), "unsupported or invalid SDP")
        self.assertNotIn(PWD, repr(caught.exception))

    def test_bounded_unambiguous_single_recvonly_h264_contract(self):
        for value in (None, True, 4, b"v=0", "", "x" * 32769,
                      OFFER + "a=x:" + "x" * 1025 + "\r\n",
                      OFFER + "a=rtcp-rsize\r\n" * 257,
                      OFFER.replace("a=recvonly", "a=sendrecv"),
                      OFFER + "m=audio 9 UDP/TLS/RTP/SAVPF 0\r\n",
                      OFFER.replace(" 108\r\n", " 108 109\r\n"),
                      OFFER.replace("H264/90000", "VP8/90000"),
                      OFFER.replace("packetization-mode=1", "packetization-mode=0"),
                      OFFER.replace("42e01f", "64001f"),
                      OFFER.replace("a=mid:0", "a=mid:abc"),
                      OFFER.replace("a=setup:actpass", "a=setup:active"),
                      OFFER.replace("a=rtcp-mux\r\n", ""),
                      OFFER.replace("c=IN IP4 0.0.0.0", "c=IN IP4 169.254.169.254"),
                      OFFER.replace("\r\n", "\r"),
                      OFFER.replace("a=recvonly", "a=recvonly\x00"),
                      OFFER.replace("a=recvonly", "a=recvonly\t"),
                      OFFER.replace("a=recvonly", "A=recvonly"),
                      OFFER + "a=unknown:thing\r\n"):
            with self.subTest(kind=type(value).__name__):
                self.reject(value)
        for line in ("a=ice-ufrag:" + UF, "a=ice-pwd:" + PWD,
                     "a=fingerprint:sha-256 " + FP, "a=mid:0", "a=recvonly",
                     "a=rtpmap:108 H264/90000", "a=rtcp-fb:108 nack"):
            with self.subTest(duplicate=line.split(":")[0]):
                self.reject(OFFER + line + "\r\n")

    def test_secret_syntax_and_exact_trusted_peer(self):
        for old, new in ((UF, "a"), (UF, "x"*257), (UF, "bad-value"),
                         (PWD, "short"), (PWD, "x"*257), (PWD, "secret!bad"),
                         (FP, "AB:"*31), ("sha-256", "sha-1")):
            self.reject(OFFER.replace(old, new))
        for peer in (True, None, 123, "8.8.8.8", "100.128.0.1", "100.63.255.255",
                     "100.088.127.41", "::ffff:100.88.127.41", "peer.local"):
            self.reject(OFFER, peer)

    def test_candidate_ssrf_negative_paths_and_hard_bounds(self):
        bad = ("8.8.8.8", "100.88.127.42", "127.0.0.1", "169.254.169.254",
               "0.0.0.0", "224.0.0.1", "255.255.255.255", "::1",
               "::ffff:100.88.127.41", "fd7a:115c:a1e0::1", "example.org",
               "metadata.google.internal", "a.local", "100.088.127.41")
        for address in bad:
            with self.subTest(address=address):
                self.reject(OFFER.replace(PEER, address))
        for old, new in ((" 1 udp ", " 2 udp "), (" 1 udp ", " 1 tcp "),
                         (" 1 udp ", " 1 UDP "),
                         ("2113937151", "4294967296"), ("2113937151", "0"),
                         ("54321", "65536"), ("54321", "80"),
                         ("54321", "-1"), ("54321", "True"),
                         ("54321", "9"*1000), ("typ host", "typ relay"),
                         ("typ host", "typ srflx"), ("typ host", "typ prflx"),
                         ("generation 0", "generation -1"),
                         ("network-cost 999", "network-cost 1000"),
                         ("generation 0", "raddr 127.0.0.1 rport 80"),
                         ("generation 0", "unknown 0"),
                         ("generation 0", "generation 0 generation 1"),
                         ("generation 0", "ufrag wrong"),
                         ("generation 0", "generation"),
                         ("candidate:1234", "candidate:" + "x"*33),
                         (" 1 udp ", " 1  udp ")):
            with self.subTest(change=new):
                self.reject(OFFER.replace(old, new))
        self.reject(OFFER + CAND + "\r\n")
        many = "\r\n".join(CAND.replace("54321", str(54000+i)) for i in range(33))
        self.reject(OFFER.replace(CAND, many))

    def test_private_and_uuid_mdns_hosts_are_stripped_never_resolved(self):
        from unittest.mock import patch
        for address in ("192.168.1.3", "10.2.3.4", "172.16.0.1",
                        "a1234567-1234-1234-1234-123456789abc.local"):
            with self.subTest(kind=address), patch("socket.getaddrinfo", side_effect=AssertionError("DNS prohibited")):
                value = OFFER.replace(PEER, address) + "a=end-of-candidates\r\n"
                result = media_sdp.validate_offer(value, expected_peer_ipv4=PEER)
                self.assertEqual(result.forwarded_candidates, 0)
                self.assertEqual(result.stripped_candidates, 1)
                self.assertNotIn("a=candidate:", result.sdp)
                self.assertNotIn("a=end-of-candidates", result.sdp)
                self.assertNotIn(address, result.sdp)
                self.assertTrue(result.requires_backend_confirmation)
        result = media_sdp.validate_offer(OFFER.replace(CAND+"\r\n", ""), expected_peer_ipv4=PEER)
        self.assertEqual(result.forwarded_candidates, 0)


def fragment(candidate=CAND.replace("54321", "54322")):
    return "\r\n".join(["a=ice-ufrag:"+UF, "a=ice-pwd:"+PWD,
        "m=video 9 UDP/TLS/RTP/SAVPF 108", "a=mid:0", candidate,
        "a=end-of-candidates", ""])

class FragmentTests(unittest.TestCase):
    def setUp(self):
        self.offer = media_sdp.validate_offer(OFFER, expected_peer_ipv4=PEER)

    def parse(self, value, binding=None, peer=PEER):
        return media_sdp.validate_ice_fragment(value, binding=binding or self.offer.binding,
                                                expected_peer_ipv4=peer)

    def test_patch_same_ice_generation_and_media(self):
        result = self.parse(fragment())
        self.assertEqual(result.forwarded_candidates, 1)
        self.assertIn("54322", result.sdp)
        self.assertTrue(result.requires_backend_confirmation)
        self.assertNotIn(PWD, repr(result))
        self.assertNotIn(UF, repr(result.binding))
        private = self.parse(fragment(CAND.replace(PEER, "10.1.2.3").replace("54321", "54323")))
        self.assertEqual(private.stripped_candidates, 1)
        self.assertNotIn("a=candidate:", private.sdp)

    def test_patch_cannot_restart_or_switch_peer_or_media(self):
        values = [None, True, fragment().replace(UF, "wrongUF"),
                  fragment().replace(PWD, "z"*24), fragment().replace("a=mid:0", "a=mid:1"),
                  fragment().replace("SAVPF 108", "SAVPF 109"),
                  fragment() + "a=ice-pwd:"+PWD+"\r\n",
                  fragment().replace("a=ice-pwd:"+PWD+"\r\n", ""),
                  fragment().replace(PEER, "8.8.8.8"),
                  fragment().replace("udp", "tcp"),
                  fragment() + "a=fingerprint:sha-256 "+FP+"\r\n",
                  fragment() + "m=video 9 UDP/TLS/RTP/SAVPF 108\r\n",
                  fragment().replace("a=mid:0", "a=mid:0\r\na=mid:0"),
                  fragment().replace("a=end-of-candidates", "a=end-of-candidates\r\n"+CAND),
                  fragment().replace(" 1 udp ", " 1  udp ")]
        for value in values:
            with self.subTest(value_type=type(value).__name__):
                with self.assertRaises(media_sdp.SDPValidationError) as caught:
                    self.parse(value)
                self.assertEqual(str(caught.exception), "unsupported or invalid SDP")
        with self.assertRaises(media_sdp.SDPValidationError):
            self.parse(fragment(), peer="100.88.127.42")
        with self.assertRaises(media_sdp.SDPValidationError):
            media_sdp.validate_ice_fragment(fragment(), binding=True, expected_peer_ipv4=PEER)

    def test_session_candidate_quota_and_replay_survive_patches(self):
        binding = self.offer.binding
        with self.assertRaises(media_sdp.SDPValidationError):
            self.parse(fragment(CAND), binding=binding)
        for i in range(31):
            result = self.parse(fragment(CAND.replace("54321", str(55000+i))), binding=binding)
            binding = result.binding
        with self.assertRaises(media_sdp.SDPValidationError):
            self.parse(fragment(CAND.replace("54321", "56000")), binding=binding)
        with self.assertRaises(media_sdp.SDPValidationError):
            self.parse(fragment(CAND.replace("54321", "55000")), binding=binding)


# Exact saved Chrome offer shape from isolated 1.22.1 feasibility, with ONLY
# origin ID, ICE credentials, fingerprint and candidate values synthesized.
# Intentionally broad codec offer, NOT proof this constrained parser can admit
# the original browser flow. No live SDP/capabilities are stored in this file.
BROWSER_OFFER = 'v=0\r\no=- 123456789 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\na=group:BUNDLE 0\r\na=extmap-allow-mixed\r\na=msid-semantic: WMS\r\nm=video 9 UDP/TLS/RTP/SAVPF 96 97 98 99 100 101 35 36 37 38 102 103 104 107 108 109 114 115 116 117 39 40 41 42 43 44 45 46 47 48 118 119 120 121 49 50 51 52 122 123 124 53\r\nc=IN IP4 0.0.0.0\r\na=rtcp:9 IN IP4 0.0.0.0\r\na=candidate:1234 1 udp 2113937151 a1234567-1234-1234-1234-123456789abc.local 54321 typ host generation 0 network-cost 999\r\na=ice-ufrag:abcdEF12\r\na=ice-pwd:abcdefghijklmnopqrstuvwx\r\na=ice-options:trickle\r\na=fingerprint:sha-256 AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB:AB\r\na=setup:actpass\r\na=mid:0\r\na=extmap:1 urn:ietf:params:rtp-hdrext:toffset\r\na=extmap:2 http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time\r\na=extmap:3 urn:3gpp:video-orientation\r\na=extmap:4 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01\r\na=extmap:5 http://www.webrtc.org/experiments/rtp-hdrext/playout-delay\r\na=extmap:6 http://www.webrtc.org/experiments/rtp-hdrext/video-content-type\r\na=extmap:7 http://www.webrtc.org/experiments/rtp-hdrext/video-timing\r\na=extmap:8 http://www.webrtc.org/experiments/rtp-hdrext/color-space\r\na=extmap:9 urn:ietf:params:rtp-hdrext:sdes:mid\r\na=extmap:10 urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id\r\na=extmap:11 urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id\r\na=recvonly\r\na=rtcp-mux\r\na=rtcp-rsize\r\na=rtcp-xr:rcvr-rtt=all\r\na=rtpmap:96 VP8/90000\r\na=rtcp-fb:96 goog-remb\r\na=rtcp-fb:96 transport-cc\r\na=rtcp-fb:96 ccm fir\r\na=rtcp-fb:96 nack\r\na=rtcp-fb:96 nack pli\r\na=rtpmap:97 rtx/90000\r\na=fmtp:97 apt=96\r\na=rtpmap:98 VP9/90000\r\na=rtcp-fb:98 goog-remb\r\na=rtcp-fb:98 transport-cc\r\na=rtcp-fb:98 ccm fir\r\na=rtcp-fb:98 nack\r\na=rtcp-fb:98 nack pli\r\na=fmtp:98 profile-id=0\r\na=rtpmap:99 rtx/90000\r\na=fmtp:99 apt=98\r\na=rtpmap:100 VP9/90000\r\na=rtcp-fb:100 goog-remb\r\na=rtcp-fb:100 transport-cc\r\na=rtcp-fb:100 ccm fir\r\na=rtcp-fb:100 nack\r\na=rtcp-fb:100 nack pli\r\na=fmtp:100 profile-id=2\r\na=rtpmap:101 rtx/90000\r\na=fmtp:101 apt=100\r\na=rtpmap:35 VP9/90000\r\na=rtcp-fb:35 goog-remb\r\na=rtcp-fb:35 transport-cc\r\na=rtcp-fb:35 ccm fir\r\na=rtcp-fb:35 nack\r\na=rtcp-fb:35 nack pli\r\na=fmtp:35 profile-id=1\r\na=rtpmap:36 rtx/90000\r\na=fmtp:36 apt=35\r\na=rtpmap:37 VP9/90000\r\na=rtcp-fb:37 goog-remb\r\na=rtcp-fb:37 transport-cc\r\na=rtcp-fb:37 ccm fir\r\na=rtcp-fb:37 nack\r\na=rtcp-fb:37 nack pli\r\na=fmtp:37 profile-id=3\r\na=rtpmap:38 rtx/90000\r\na=fmtp:38 apt=37\r\na=rtpmap:102 H264/90000\r\na=rtcp-fb:102 goog-remb\r\na=rtcp-fb:102 transport-cc\r\na=rtcp-fb:102 ccm fir\r\na=rtcp-fb:102 nack\r\na=rtcp-fb:102 nack pli\r\na=fmtp:102 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42001f\r\na=rtpmap:103 rtx/90000\r\na=fmtp:103 apt=102\r\na=rtpmap:104 H264/90000\r\na=rtcp-fb:104 goog-remb\r\na=rtcp-fb:104 transport-cc\r\na=rtcp-fb:104 ccm fir\r\na=rtcp-fb:104 nack\r\na=rtcp-fb:104 nack pli\r\na=fmtp:104 level-asymmetry-allowed=1;packetization-mode=0;profile-level-id=42001f\r\na=rtpmap:107 rtx/90000\r\na=fmtp:107 apt=104\r\na=rtpmap:108 H264/90000\r\na=rtcp-fb:108 goog-remb\r\na=rtcp-fb:108 transport-cc\r\na=rtcp-fb:108 ccm fir\r\na=rtcp-fb:108 nack\r\na=rtcp-fb:108 nack pli\r\na=fmtp:108 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42e01f\r\na=rtpmap:109 rtx/90000\r\na=fmtp:109 apt=108\r\na=rtpmap:114 H264/90000\r\na=rtcp-fb:114 goog-remb\r\na=rtcp-fb:114 transport-cc\r\na=rtcp-fb:114 ccm fir\r\na=rtcp-fb:114 nack\r\na=rtcp-fb:114 nack pli\r\na=fmtp:114 level-asymmetry-allowed=1;packetization-mode=0;profile-level-id=42e01f\r\na=rtpmap:115 rtx/90000\r\na=fmtp:115 apt=114\r\na=rtpmap:116 H264/90000\r\na=rtcp-fb:116 goog-remb\r\na=rtcp-fb:116 transport-cc\r\na=rtcp-fb:116 ccm fir\r\na=rtcp-fb:116 nack\r\na=rtcp-fb:116 nack pli\r\na=fmtp:116 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=4d001f\r\na=rtpmap:117 rtx/90000\r\na=fmtp:117 apt=116\r\na=rtpmap:39 H264/90000\r\na=rtcp-fb:39 goog-remb\r\na=rtcp-fb:39 transport-cc\r\na=rtcp-fb:39 ccm fir\r\na=rtcp-fb:39 nack\r\na=rtcp-fb:39 nack pli\r\na=fmtp:39 level-asymmetry-allowed=1;packetization-mode=0;profile-level-id=4d001f\r\na=rtpmap:40 rtx/90000\r\na=fmtp:40 apt=39\r\na=rtpmap:41 H264/90000\r\na=rtcp-fb:41 goog-remb\r\na=rtcp-fb:41 transport-cc\r\na=rtcp-fb:41 ccm fir\r\na=rtcp-fb:41 nack\r\na=rtcp-fb:41 nack pli\r\na=fmtp:41 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=f4001f\r\na=rtpmap:42 rtx/90000\r\na=fmtp:42 apt=41\r\na=rtpmap:43 H264/90000\r\na=rtcp-fb:43 goog-remb\r\na=rtcp-fb:43 transport-cc\r\na=rtcp-fb:43 ccm fir\r\na=rtcp-fb:43 nack\r\na=rtcp-fb:43 nack pli\r\na=fmtp:43 level-asymmetry-allowed=1;packetization-mode=0;profile-level-id=f4001f\r\na=rtpmap:44 rtx/90000\r\na=fmtp:44 apt=43\r\na=rtpmap:45 AV1/90000\r\na=rtcp-fb:45 goog-remb\r\na=rtcp-fb:45 transport-cc\r\na=rtcp-fb:45 ccm fir\r\na=rtcp-fb:45 nack\r\na=rtcp-fb:45 nack pli\r\na=fmtp:45 level-idx=5;profile=0;tier=0\r\na=rtpmap:46 rtx/90000\r\na=fmtp:46 apt=45\r\na=rtpmap:47 AV1/90000\r\na=rtcp-fb:47 goog-remb\r\na=rtcp-fb:47 transport-cc\r\na=rtcp-fb:47 ccm fir\r\na=rtcp-fb:47 nack\r\na=rtcp-fb:47 nack pli\r\na=fmtp:47 level-idx=5;profile=1;tier=0\r\na=rtpmap:48 rtx/90000\r\na=fmtp:48 apt=47\r\na=rtpmap:118 H264/90000\r\na=rtcp-fb:118 goog-remb\r\na=rtcp-fb:118 transport-cc\r\na=rtcp-fb:118 ccm fir\r\na=rtcp-fb:118 nack\r\na=rtcp-fb:118 nack pli\r\na=fmtp:118 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=64001f\r\na=rtpmap:119 rtx/90000\r\na=fmtp:119 apt=118\r\na=rtpmap:120 H264/90000\r\na=rtcp-fb:120 goog-remb\r\na=rtcp-fb:120 transport-cc\r\na=rtcp-fb:120 ccm fir\r\na=rtcp-fb:120 nack\r\na=rtcp-fb:120 nack pli\r\na=fmtp:120 level-asymmetry-allowed=1;packetization-mode=0;profile-level-id=64001f\r\na=rtpmap:121 rtx/90000\r\na=fmtp:121 apt=120\r\na=rtpmap:49 H265/90000\r\na=rtcp-fb:49 goog-remb\r\na=rtcp-fb:49 transport-cc\r\na=rtcp-fb:49 ccm fir\r\na=rtcp-fb:49 nack\r\na=rtcp-fb:49 nack pli\r\na=fmtp:49 level-id=180;profile-id=1;tier-flag=0;tx-mode=SRST\r\na=rtpmap:50 rtx/90000\r\na=fmtp:50 apt=49\r\na=rtpmap:51 H265/90000\r\na=rtcp-fb:51 goog-remb\r\na=rtcp-fb:51 transport-cc\r\na=rtcp-fb:51 ccm fir\r\na=rtcp-fb:51 nack\r\na=rtcp-fb:51 nack pli\r\na=fmtp:51 level-id=180;profile-id=2;tier-flag=0;tx-mode=SRST\r\na=rtpmap:52 rtx/90000\r\na=fmtp:52 apt=51\r\na=rtpmap:122 red/90000\r\na=rtpmap:123 rtx/90000\r\na=fmtp:123 apt=122\r\na=rtpmap:124 ulpfec/90000\r\na=rtpmap:53 flexfec-03/90000\r\na=rtcp-fb:53 goog-remb\r\na=rtcp-fb:53 transport-cc\r\na=fmtp:53 repair-window=10000000\r\n'

class BrowserShapeTests(unittest.TestCase):
    def test_original_broad_codec_offer_requires_explicit_codec_preferences(self):
        with self.assertRaises(media_sdp.SDPValidationError):
            media_sdp.validate_offer(BROWSER_OFFER, expected_peer_ipv4=PEER)

    def test_real_shape_narrowed_to_single_baseline_h264(self):
        # Models setCodecPreferences(H264/PT108), not a new invented SDP dialect.
        lines = []
        for line in BROWSER_OFFER.splitlines():
            if line.startswith("m="):
                line = "m=video 9 UDP/TLS/RTP/SAVPF 108"
            elif line.startswith(("a=rtpmap:", "a=fmtp:", "a=rtcp-fb:")):
                if line.split(":", 1)[1].split(" ", 1)[0] != "108":
                    continue
            lines.append(line)
        result = media_sdp.validate_offer("\r\n".join(lines)+"\r\n", expected_peer_ipv4=PEER)
        self.assertEqual(result.forwarded_candidates, 0)
        self.assertEqual(result.stripped_candidates, 1)
        self.assertNotIn(".local", result.sdp)
        self.assertTrue(result.requires_backend_confirmation)


class CandidateOrderingTests(unittest.TestCase):
    def test_candidate_after_end_marker_is_ambiguous(self):
        value = OFFER.replace(CAND, "a=end-of-candidates\r\n" + CAND)
        with self.assertRaises(media_sdp.SDPValidationError):
            media_sdp.validate_offer(value, expected_peer_ipv4=PEER)

    def test_all_duplicate_candidate_endpoints_rejected(self):
        value = OFFER + CAND.replace("candidate:1234", "candidate:5678").replace("generation 0 network-cost 999", "network-cost 999 generation 0") + "\r\n"
        with self.assertRaises(media_sdp.SDPValidationError):
            media_sdp.validate_offer(value, expected_peer_ipv4=PEER)

    def test_multiple_candidates_are_quota_bounded_and_secret_ufrag_checked(self):
        value = OFFER.replace(CAND, CAND+" ufrag "+UF+" network-id 0")
        result = media_sdp.validate_offer(value.replace("\r\n", "\n"), expected_peer_ipv4=PEER)
        self.assertIn("\r\n", result.sdp)
        self.assertEqual(result.forwarded_candidates, 1)
        value = OFFER.replace(CAND, "\r\n".join(CAND.replace("54321", str(54000+i)) for i in range(32)))
        result = media_sdp.validate_offer(value, expected_peer_ipv4=PEER)
        self.assertEqual(result.forwarded_candidates, 32)


class SyntaxBoundaryTests(unittest.TestCase):
    def test_numeric_origin_overflow_is_rejected(self):
        for origin in ("18446744073709551616", "9"*21):
            with self.assertRaises(media_sdp.SDPValidationError):
                media_sdp.validate_offer(OFFER.replace("123456789", origin), expected_peer_ipv4=PEER)
        with self.assertRaises(media_sdp.SDPValidationError):
            media_sdp.validate_offer(OFFER.replace("123456789 2 IN", "123456789 18446744073709551616 IN"), expected_peer_ipv4=PEER)

    def test_ascii_grammar_and_scope_never_have_parser_error_details(self):
        changes = [("a=recvonly", "a=recvonly"+chr(i)) for i in range(32) if i not in (10,13)]
        changes += [("a=recvonly", "a=recvonly\x7f"), ("s=-", "s=é"),
                    ("a=mid:0", "a=mid:00"), ("H264/90000", "h264/90000"),
                    ("a=setup:actpass", "a=setup:ACTPASS"),
                    ("a=recvonly", "a=recvonly:"),
                    ("a=rtpmap:108 H264", "a=rtpmap:109 H264"),
                    ("m=video 9", "m=video 0"),
                    ("a=group:BUNDLE 0", "a=group:BUNDLE 1"),
                    ("o=-", "o=http://invalid"),
                    ("a=mid:0", "a=mid:0\r\n\r\n"),
                    ("a=ice-options:trickle", "a=ice-options:trickle ice2"),
                    ("a=extmap:9 urn:ietf:params:rtp-hdrext:sdes:mid", "a=extmap:9 https://untrusted.invalid/probe")]
        for old, new in changes:
            with self.subTest(case=changes.index((old,new))):
                with self.assertRaises(media_sdp.SDPValidationError) as caught:
                    media_sdp.validate_offer(OFFER.replace(old,new), expected_peer_ipv4=PEER)
                self.assertEqual(str(caught.exception), "unsupported or invalid SDP")
        # Session/media inheritance is deliberately unsupported: no dual values.
        value = OFFER.replace("a=group:BUNDLE 0", "a=group:BUNDLE 0\r\na=ice-ufrag:"+UF)
        with self.assertRaises(media_sdp.SDPValidationError):
            media_sdp.validate_offer(value, expected_peer_ipv4=PEER)
