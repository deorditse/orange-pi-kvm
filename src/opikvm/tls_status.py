"""Read-only projection of root-published public certificate activation evidence.

Never reads certificates/keys or invokes a helper. All path components are opened
relative to already validated directory descriptors, without following symlinks.
"""
from __future__ import annotations

import json
import os
import re
import stat
import time
import uuid
from pathlib import Path

STATUS_PATH = Path('/var/lib/opikvm-tls/status.json')
APPROVED_DOMAIN = 'orangepizero2w.taila06ad9.ts.net'
PHASES = {'ready', 'waiting', 'failed', 'renewing'}
ERRORS = {'preparation_failed', 'missing_config', 'identity_mismatch', 'missing_prerequisite',
          'issuance_failed', 'validation_failed', 'activation_failed', 'readback_failed',
          'update_pending', 'lock_busy', 'cooldown', 'timeout', 'expired', 'boot_mismatch',
          'invalid_status', 'unavailable', 'consent_required', 'daemon_unavailable',
          'state_invalid', 'rollback_failed'}
FIELDS = {'version', 'phase', 'domain', 'fingerprint', 'not_after', 'activated_at', 'boot_id', 'retry_at', 'error'}
MAX_BYTES = 4096


def _boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def _trusted(descriptor, directory=False):
    info = os.fstat(descriptor)
    if info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError('untrusted metadata')
    if directory:
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o111 != 0o111:
            raise ValueError('untrusted directory')
    elif not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o644 or info.st_size > MAX_BYTES:
        raise ValueError('untrusted file')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate metadata field')
        result[key] = value
    return result


def _read_public():
    path = STATUS_PATH
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('invalid fixed path')
    descriptor = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        _trusted(descriptor, directory=True)
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            _trusted(descriptor, directory=True)
        file_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=descriptor)
        try:
            _trusted(file_fd)
            raw = os.read(file_fd, MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError('oversized metadata')
            return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
        finally:
            os.close(file_fd)
    finally:
        os.close(descriptor)


def _epoch(value):
    return type(value) is int and 0 < value <= 253402300799


def _projection(phase='waiting', error=None, domain=None, expires_at=None, ready=False):
    return dict(ready=ready, domain=domain, expires_at=expires_at, phase=phase, error=error)


def read_tls_status(own_domain, connected):
    """Return only controlled public readiness, bound to this daemon and boot."""
    if connected is not True or own_domain != APPROVED_DOMAIN:
        return _projection(error='identity_mismatch')
    try:
        value = _read_public()
        if (not isinstance(value, dict) or set(value) - FIELDS
                or type(value.get('version')) is not int or value['version'] != 1
                or not isinstance(value.get('phase'), str) or value['phase'] not in PHASES
                or value.get('domain') != APPROVED_DOMAIN
                or ('retry_at' in value and not _epoch(value['retry_at']))
                or (value.get('error') is not None and
                    (not isinstance(value['error'], str) or value['error'] not in ERRORS))):
            raise ValueError('invalid metadata')
        phase = value['phase']
        if phase != 'ready':
            return _projection(phase, value.get('error'), APPROVED_DOMAIN)
        fingerprint = value.get('fingerprint')
        expiry, activated = value.get('not_after'), value.get('activated_at')
        boot = value.get('boot_id')
        if (not isinstance(fingerprint, str) or not re.fullmatch('[a-f0-9]{64}', fingerprint)
                or not _epoch(expiry) or not _epoch(activated) or activated >= expiry
                or activated > time.time() or not isinstance(boot, str) or str(uuid.UUID(boot)) != boot):
            raise ValueError('invalid activation')
        if boot != _boot_id():
            return _projection(error='boot_mismatch', domain=APPROVED_DOMAIN)
        if expiry <= time.time():
            return _projection(error='expired', domain=APPROVED_DOMAIN)
        return _projection('ready', value.get('error'), APPROVED_DOMAIN, expiry, True)
    except FileNotFoundError:
        return _projection(error='unavailable')
    except (OSError, ValueError, TypeError, RecursionError):
        return _projection('failed', 'invalid_status')
