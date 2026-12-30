"""Bounded acceptance rerun with exact byte binding and stress counts."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT = Path('/Users/dmitrijdeordice/.hermes/profiles/my-projects/worktrees/orange-pi-kvm-latency')
EXPECTED = {
    'src/opikvm/video.py': 'b63333783b413cd55311ecb3fec2d3a1e729b5a343eea2586b199c8f3efad02a',
    'src/opikvm/video_worker.py': '125a7d9ab6d3c8d6a1cfb2d7f9ed330e2baa86fe46710f636688523c61b42f38',
    'src/opikvm/media_adaptation.py': '0f1e2ce19526d8bf92654c610e153c2b5fa4d2c05be261600e977664379c339c',
    'tests/test_video_freshness.py': '18d4692537edfb051de592beec71f2f61a5b3b54a4e0f829221eee1e9e764f1b',
    'tests/test_media_adaptation.py': 'dbeafb71eaac99aeef9ced94f47cf3a1e2f83011fc6b43ae265560c2630e8158',
}

def binding():
    result = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in EXPECTED}
    assert result == EXPECTED, result
    assert all((ROOT / p).stat().st_mode & 0o777 == 0o644 for p in EXPECTED)
    return result

before = binding()
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'src')]
probe = Path(__file__).with_name('media_acceptance_independent_20261230.py')
spec = importlib.util.spec_from_file_location('independent_media_probes', probe)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
loader = unittest.TestLoader()
modules = ['test_video', 'test_video_freshness', 'test_media_adaptation',
           'test_media_feed', 'test_media_policy', 'test_media_sdp', 'test_media_provider']
workers = [
    'test_video_worker.VideoWorkerTests.test_cancel_during_spawn_still_reaps_the_created_process',
    'test_video_worker.VideoWorkerTests.test_repeated_cancel_during_spawn_reaps_before_return',
    'test_video_worker.VideoWorkerTests.test_unplugged_or_exited_capture_is_rate_limited',
    'test_video_worker.VideoWorkerTests.test_disconnected_viewer_is_removed',
]

def test_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        else:
            yield test.id()

base = unittest.TestSuite([loader.loadTestsFromName(m) for m in modules] +
                          [loader.loadTestsFromName(n) for n in workers] +
                          [loader.loadTestsFromModule(module)])
unique_ids = sorted(set(test_ids(base)))
assert len(unique_ids) == 80, len(unique_ids)
runner = unittest.TextTestRunner(verbosity=1)
started = time.monotonic()
result = runner.run(base)
round_results = []
for index in range(10):
    stress = unittest.TestSuite([loader.loadTestsFromName('test_video_freshness'),
                                 loader.loadTestsFromModule(module)])
    current = runner.run(stress)
    round_results.append({'round': index + 1, 'testsRun': current.testsRun,
                          'failures': len(current.failures), 'errors': len(current.errors),
                          'skips': len(current.skipped)})
    if not current.wasSuccessful():
        break
assert binding() == before
passed = result.wasSuccessful() and len(round_results) == 10 and all(
    not r['failures'] and not r['errors'] and not r['skips'] for r in round_results)
print(json.dumps({
    'passed': passed,
    'baseline_suite': {'testsRun': result.testsRun, 'failures': len(result.failures),
                       'errors': len(result.errors), 'skips': len(result.skipped)},
    'stress_rounds': round_results,
    'unique_test_ids_count': len(unique_ids),
    'total_test_invocations': result.testsRun + sum(r['testsRun'] for r in round_results),
    'elapsed_seconds': round(time.monotonic() - started, 3),
    'sha256': before,
    'probe_sha256': hashlib.sha256(probe.read_bytes()).hexdigest(),
    'candidate_tree': subprocess.check_output(['git', 'write-tree'], cwd=ROOT, text=True).strip(),
    'python': sys.version,
}, indent=2))
sys.exit(0 if passed else 1)
