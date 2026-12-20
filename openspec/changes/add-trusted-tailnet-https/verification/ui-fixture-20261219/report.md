# Current-source rendered UI acceptance — 2026-12-19

LOCAL FIXTURE ONLY: synthetic API state, actual candidate web assets. No production credentials, enrollment, network mutation, video or HID. Fresh browser profile; not a real authenticated device journey.

- 21/21 cells: TLS pending/failed/ready × CSS widths 320, 360, 430, 639, 640, 641, 1280.
- Expected origin/application markers confirmed; no captured page errors, document overflow or clipped visible control rectangles.
- Pending/failed states contain no remote management link; ready state exposes only the approved own FQDN.
- Actual scheduled settings status poll observed: 38 → 39 requests; no POST/media/input requests, settings remained displayed and no page errors.
- Six state/width captures and the post-poll settings capture preserved. Screenshots visually inspected at pending initial state, ready desktop and settings after poll.
- Temporary loopback fixture listener stopped through its fixture-only shutdown endpoint.
- Main-source contents/modes still match passed 107-file native binding 9c3a15ee05039793d0f8de5823d63c658b6c69114881d1bd109089c8d091636b.

This closes rendered fixture checks, not actual certificate trust, physical video/input, namespace or installed acceptance.
