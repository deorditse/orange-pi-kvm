#!/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9 -I
"""Standalone, stdlib-only macOS single-host compatibility job (Python 3.9+).

Never import the application or user configuration. ``capture`` requires a
normal owner TTY and writes only confirmed initial JSON pins to stdout; keep
that output private/local, outside Git. ``inspect`` is read-only. ``reconcile``
and ``cleanup`` require the installed trusted root context and NEVER execute
Tailscale CLI: historical IDs are audit, not a runtime identity/online proof.
"""
import contextlib
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
import uuid
import ipaddress
import json
import re

TAILSCALE = '/Applications/Tailscale.app/Contents/MacOS/Tailscale'

TARGET = '100.88.127.40'
PEER6 = 'fd7a:115c:a1e0::6b32:7f29'
PEER_FQDN = 'orangepizero2w.taila06ad9.ts.net'


class Refusal(RuntimeError):
    """Controlled fail-closed observation; never include command output."""


class CommandFailure(Refusal):
    def __init__(self, returncode):
        super().__init__('fixed command failed')
        self.returncode = returncode


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Refusal('duplicate JSON field')
        result[key] = value
    return result


def decode(text):
    try:
        return json.loads(text, object_pairs_hook=unique_object)
    except (ValueError, TypeError):
        raise Refusal('invalid JSON') from None


def validate_config(config):
    if (not isinstance(config, dict) or set(config) != {'version', 'own_ips', 'self_id', 'peer_id'}
            or type(config['version']) is not int or config['version'] != 1
            or not isinstance(config['own_ips'], list) or len(config['own_ips']) != 2):
        raise Refusal('invalid local identity configuration')
    for key in ('self_id', 'peer_id'):
        if not isinstance(config[key], str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', config[key]):
            raise Refusal('invalid pinned identity token')
    try:
        ips = [ipaddress.ip_address(ip) for ip in config['own_ips']]
        if (any(str(ip) != original for ip, original in zip(ips, config['own_ips']))
                or {ip.version for ip in ips} != {4, 6}
                or config['self_id'] == config['peer_id']
                or any(str(ip) in (TARGET, PEER6) for ip in ips)
                or any(ip not in ipaddress.ip_network('100.64.0.0/10' if ip.version == 4
                                                     else 'fd7a:115c:a1e0::/48') for ip in ips)):
            raise Refusal('invalid pinned workstation addresses')
    except (ValueError, TypeError):
        raise Refusal('invalid pinned workstation addresses') from None


def capture_identity(text):
    # Parse initial owner capture only; never execute this producer as root.
    data = decode(text)
    try:
        matches = [peer for peer in data['Peer'].values()
                   if TARGET in peer['TailscaleIPs'] or PEER6 in peer['TailscaleIPs']]
        if len(matches) != 1:
            raise Refusal('ambiguous fixed peer')
        config = {'version': 1, 'own_ips': data['Self']['TailscaleIPs'],
                  'self_id': data['Self']['ID'], 'peer_id': matches[0]['ID']}
    except (KeyError, TypeError, AttributeError):
        raise Refusal('cannot capture local identity') from None
    validate_config(config)
    verify_status(text, config)
    return config


def verify_status(text, config):
    validate_config(config)
    data = decode(text)
    try:
        own = data['Self']
        if (data['BackendState'] != 'Running' or own['ID'] != config['self_id']
                or sorted(own['TailscaleIPs']) != sorted(config['own_ips'])
                or sorted(data['TailscaleIPs']) != sorted(config['own_ips'])):
            raise Refusal('workstation identity mismatch')
        matches = [peer for peer in data['Peer'].values()
                   if TARGET in peer['TailscaleIPs'] or PEER6 in peer['TailscaleIPs']]
        if (len(matches) != 1 or matches[0]['ID'] != config['peer_id']
                or matches[0]['DNSName'] != PEER_FQDN + '.'
                or matches[0]['Online'] is not True
                or sorted(matches[0]['TailscaleIPs']) != sorted([TARGET, PEER6])):
            raise Refusal('peer identity mismatch')
    except (KeyError, TypeError, AttributeError):
        raise Refusal('incomplete status') from None


def parse_route(text, target):
    fields = {}
    for line in text.splitlines():
        if ':' not in line:
            continue
        key, value = (part.strip() for part in line.split(':', 1))
        if key in fields:
            raise Refusal('duplicate route field')
        fields[key] = value
    try:
        flags = fields['flags']
        if not re.fullmatch(r'<[A-Z0-9_,]+>', flags):
            raise Refusal('invalid route flags')
        tokens = flags[1:-1].split(',')
        if len(tokens) != len(set(tokens)) or 'UP' not in tokens:
            raise Refusal('invalid route flags')
        if (fields['route to'] != target
                or not re.fullmatch(r'[a-z][a-z0-9]{0,15}', fields['interface'])):
            raise Refusal('unexpected route identity')
        ipaddress.ip_address(fields['destination'])
        return {'destination': fields['destination'], 'interface': fields['interface'],
                'gateway': fields.get('gateway'), 'mask': fields.get('mask'),
                'flags': sorted(tokens)}
    except (KeyError, ValueError):
        raise Refusal('incomplete route') from None


def parse_interface(text, name, own_ips):
    lines = text.splitlines()
    if not lines or not re.fullmatch(r'utun[0-9]{1,5}', name):
        raise Refusal('invalid Tailscale interface')
    match = re.fullmatch(re.escape(name) + r': flags=[0-9a-fA-F]+<([^>]+)> mtu [0-9]+', lines[0])
    if not match or not {'UP', 'RUNNING', 'POINTOPOINT'}.issubset(match[1].split(',')):
        raise Refusal('inactive Tailscale interface')
    addresses = []
    for line in lines[1:]:
        if line and not line[0].isspace():
            raise Refusal('multiple interface headers')
        parts = line.split()
        if parts and parts[0] in ('inet', 'inet6'):
            try:
                address = ipaddress.ip_address(parts[1].split('%')[0])
                if address.version != (4 if parts[0] == 'inet' else 6):
                    raise Refusal('interface address family mismatch')
                addresses.append(str(address))
            except (ValueError, IndexError):
                raise Refusal('malformed interface address') from None
    if (len(addresses) != len(set(addresses)) or not set(own_ips).issubset(addresses)
            or any(address not in own_ips and not (ipaddress.ip_address(address).version == 6
                                                    and ipaddress.ip_address(address).is_link_local)
                   for address in addresses)):
        raise Refusal('interface identity mismatch')


def observe(run_command, config):
    # Historical IDs are audit only. Root proves only kernel route/own IPs.
    validate_config(config)
    peer = parse_route(run_command(['/sbin/route', '-n', 'get', '-inet6', PEER6]), PEER6)
    name = peer['interface']
    if (not re.fullmatch(r'utun[0-9]{1,5}', name) or peer['destination'] != PEER6
            or peer['gateway'] is not None
            or 'HOST' not in peer['flags']
            or not set(peer['flags']).issubset({'UP', 'HOST', 'DONE', 'STATIC', 'WASCLONED', 'IFSCOPE', 'IFREF'})):
        raise Refusal('peer IPv6 does not identify a direct Tailscale interface')
    parse_interface(run_command(['/sbin/ifconfig', name]), name, config['own_ips'])
    current = parse_route(run_command(['/sbin/route', '-n', 'get', '-inet', TARGET]), TARGET)
    return name, current


def direct_host(current, name):
    return (current['destination'] == TARGET and current['interface'] == name
            and current['gateway'] is None
            and {'UP', 'HOST', 'STATIC'}.issubset(current['flags'])
            and set(current['flags']).issubset({'UP', 'HOST', 'STATIC', 'DONE', 'IFSCOPE', 'IFREF'}))


def replaceable(current):
    flags = set(current['flags'])
    if not flags.issubset({'UP', 'HOST', 'GATEWAY', 'DONE', 'STATIC', 'PRCLONING',
                           'WASCLONED', 'IFSCOPE', 'IFREF', 'CLONING', 'LLINFO'}):
        return False
    if 'HOST' in flags:
        return current['destination'] == TARGET and 'WASCLONED' in flags and 'STATIC' not in flags
    try:
        network = ipaddress.ip_network(current['destination'] + '/' + current['mask'], strict=True)
        return ipaddress.ip_address(TARGET) in network and network.prefixlen < 32
    except (ValueError, TypeError):
        return False


def uncertain(save, record):
    # Preserve the primary failure if even durable evidence publication fails.
    try:
        save(dict(record, phase='uncertain'))
    except Exception:
        pass


def kernel_boot(run_command):
    text = run_command(['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid'])
    if not re.fullmatch(r'[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}\n', text):
        raise Refusal('missing or ambiguous kernel boot session')
    return text[:-1]


def interface_incarnation(run_command, name):
    # Apple ifconfig -v exposes SIOCGIFGENERATIONID. XNU increments the
    # 64-bit creation counter on allocation AND deletion (kpi_interface.c,
    # dlil.c); unlike a name/index, this binds one incarnation within a boot.
    if not re.fullmatch(r'utun[0-9]{1,5}', name):
        raise Refusal('invalid incarnation interface')
    text = run_command(['/sbin/ifconfig', '-v', name])
    lines = text.splitlines()
    if (not text.endswith('\n') or not lines
            or not re.fullmatch(re.escape(name) + r': flags=[0-9a-fA-F]+<[A-Z,]+> mtu [0-9]+ index [1-9][0-9]{0,4}', lines[0])
            or any(line and not line[0].isspace() for line in lines[1:])):
        raise Refusal('incomplete interface incarnation')
    generations = [line.strip() for line in lines[1:] if line.strip().startswith('generation')]
    if len(generations) != 1 or not re.fullmatch(r'generation id: [1-9][0-9]{0,19}', generations[0]):
        raise Refusal('missing or ambiguous interface incarnation')
    generation = int(generations[0].split(': ')[1])
    if generation >= 2 ** 64:
        raise Refusal('invalid interface incarnation')
    return generation


def owned_entry_absent(run_command, current):
    # Apple network_cmds netstat/route.c routepr uses unfiltered NET_RT_DUMP2;
    # -a includes protocol clones, -n prints full numeric IPv4 addresses. There
    # is no interface/scope filter. Parse EVERY row, not just a target grep.
    text = run_command(['/usr/sbin/netstat', '-rna', '-f', 'inet'])
    lines = text.splitlines()
    if (len(text) > 2097152 or not text.endswith('\n')
            or not re.fullmatch(r'[\x20-\x7e\n\t]+', text) or len(lines) < 5
            or lines[:3] != ['Routing tables', '', 'Internet:']
            or lines[3].split() != ['Destination', 'Gateway', 'Flags', 'Netif', 'Expire']):
        raise Refusal('incomplete numeric IPv4 route inventory')
    keys, hosts = set(), []
    for line in lines[4:]:
        fields = line.split()
        if len(fields) not in (4, 5):
            raise Refusal('malformed route inventory row')
        destination, gateway, flags, interface = fields[:4]
        # netstat limits flags to 10 and interface names to 14 columns;
        # reaching either limit is potentially truncated, not absence proof.
        if (not re.fullmatch(r'[a-z][a-z0-9]{0,12}', interface)
                or not re.fullmatch(r'[UGHRDMmdCXLS12Wc3BbIiYrg]+', flags)
                or len(flags) != len(set(flags)) or len(flags) >= 10
                or len(fields) == 5 and not re.fullmatch(r'!|[1-9][0-9]{0,9}', fields[4])):
            raise Refusal('ambiguous route inventory fields')
        try:
            if not (re.fullmatch(r'link#[1-9][0-9]{0,4}', gateway)
                    or re.fullmatch(r'(?:[0-9a-f]{1,2}:){5}[0-9a-f]{1,2}', gateway)):
                if str(ipaddress.IPv4Address(gateway)) != gateway:
                    raise ValueError()
            if destination == 'default':
                network = ipaddress.IPv4Network('0.0.0.0/0')
            else:
                match = re.fullmatch(r'([0-9]+(?:\.[0-9]+){0,3})(?:/(0|[1-9][0-9]?))?', destination)
                if not match:
                    raise ValueError()
                octets = match[1].split('.')
                address = '.'.join(octets + ['0'] * (4 - len(octets)))
                prefix = int(match[2]) if match[2] is not None else len(octets) * 8
                network = ipaddress.IPv4Network(address + '/' + str(prefix), strict=True)
                if str(network.network_address) != address:
                    raise ValueError()
            if 'H' in flags and network.prefixlen != 32:
                raise ValueError()
        except ValueError:
            raise Refusal('non-numeric or ambiguous IPv4 inventory') from None
        key = (str(network), interface, 'I' in flags)
        if key in keys:
            raise Refusal('duplicate route inventory entry')
        keys.add(key)
        if network.prefixlen == 32 and str(network.network_address) == TARGET:
            hosts.append((flags, interface))
    # A selected nonstatic clone can be the eligible fallback, not the old
    # STATIC claim. Any other target host in ANY scope prevents expiration.
    return all('W' in flags and 'S' not in flags and interface == current['interface']
               and 'WASCLONED' in current['flags'] and replaceable(current)
               for flags, interface in hosts)


def validate_record(record):
    if (not isinstance(record, dict) or set(record) != {'version', 'boot', 'incarnation', 'phase', 'interface', 'baseline', 'route'}
            or type(record['version']) is not int or record['version'] != 2
            or not isinstance(record['boot'], str)
            or not re.fullmatch(r'[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}', record['boot'])
            or type(record['incarnation']) is not int or not 0 < record['incarnation'] < 2 ** 64
            or record['phase'] not in ('owned', 'absent')
            or not isinstance(record['interface'], str)
            or not re.fullmatch(r'utun[0-9]{1,5}', record['interface'])
            or not isinstance(record['baseline'], dict)):
        raise Refusal('uncertain or invalid ownership record')
    try:
        if not replaceable(record['baseline']):
            raise Refusal('invalid baseline')
        if record['phase'] == 'owned' and not direct_host(record['route'], record['interface']):
            raise Refusal('invalid owned route')
    except (TypeError, KeyError, AttributeError):
        raise Refusal('invalid ownership record') from None


def cleanup(run_command, config, record, save):
    if record is None:
        return 'not-owned'
    validate_record(record)
    boot = kernel_boot(run_command)
    name, current = observe(run_command, config)
    if record['phase'] == 'absent':
        return 'not-owned'
    if record['boot'] != boot:
        # A previous kernel's claim cannot authorize deleting any current entry,
        # even one with identical names/addresses. Retire only old metadata.
        save(dict(record, boot=boot, phase='absent', route=None))
        return 'expired'
    if name == record['interface'] and interface_incarnation(run_command, name) != record['incarnation']:
        save(dict(record, phase='absent', route=None))
        return 'expired'
    if current != record['route']:
        # An effective lookup is not a full route-table inventory: the old
        # owned entry could still exist under another scope. Never silently
        # discard its evidence just because a broader route is now selected.
        if not owned_entry_absent(run_command, current):
            raise Refusal('owned route independently changed or disappeared')
        if observe(run_command, config) != (name, current) or kernel_boot(run_command) != boot:
            raise Refusal('observations changed before claim expiration')
        if not owned_entry_absent(run_command, current):
            raise Refusal('route absence changed before claim expiration')
        save(dict(record, phase='absent', route=None))
        return 'expired'
    if interface_incarnation(run_command, record['interface']) != record['incarnation']:
        save(dict(record, phase='absent', route=None))
        return 'expired'
    pending = dict(record, phase='deleting')
    save(pending)
    try:
        if (observe(run_command, config) != (name, current) or kernel_boot(run_command) != boot
                or interface_incarnation(run_command, record['interface']) != record['incarnation']):
            raise Refusal('observations changed before delete')
        run_command(['/sbin/route', '-n', 'delete', '-host', TARGET, '-interface', record['interface']])
        _, checked = observe(run_command, config)
        if (checked == current or not replaceable(checked) or kernel_boot(run_command) != boot
                or interface_incarnation(run_command, record['interface']) != record['incarnation']):
            raise Refusal('route delete readback failed')
        save(dict(record, phase='absent', route=None))
    except Exception:
        uncertain(save, pending)
        raise
    return 'removed'


def reconcile(run_command, config, record, save):
    boot = kernel_boot(run_command)
    name, current = observe(run_command, config)
    incarnation = interface_incarnation(run_command, name)
    baseline = current
    if record is not None:
        validate_record(record)
        baseline = record['baseline']
        if record['boot'] != boot or (name == record['interface'] and incarnation != record['incarnation']):
            save(dict(record, boot=boot, phase='absent', route=None))
            record = None
            baseline = current
        if record is not None and record['phase'] == 'owned':
            if current == record['route'] and name == record['interface']:
                return 'owned'
            cleanup(run_command, config, record, save)
            name, current = observe(run_command, config)
    if direct_host(current, name):
        return 'foreign-correct'
    if not replaceable(current):
        raise Refusal('foreign or ambiguous host route')
    pending = {'version': 2, 'boot': boot, 'incarnation': incarnation,
               'phase': 'adding', 'interface': name, 'baseline': baseline, 'route': None}
    save(pending)
    try:
        if (observe(run_command, config) != (name, current) or kernel_boot(run_command) != boot
                or interface_incarnation(run_command, name) != incarnation):
            raise Refusal('observations changed before add')
        run_command(['/sbin/route', '-n', 'add', '-host', TARGET, '-interface', name])
        checked_name, checked_route = observe(run_command, config)
        if (checked_name != name or not direct_host(checked_route, name) or kernel_boot(run_command) != boot
                or interface_incarnation(run_command, name) != incarnation):
            raise Refusal('route add readback failed')
        save(dict(pending, phase='owned', route=checked_route))
    except Exception:
        uncertain(save, pending)
        raise
    return 'owned'


# Fixed resources. /private/var is the canonical macOS spelling of /var;
# no general-purpose symlink resolution is permitted at the trust boundary.
CODE = '/Library/PrivilegedHelperTools/opikvm-route-compat.py'
CONFIG_DIR = '/Library/Application Support/OrangePiKVM'
CONFIG = CONFIG_DIR + '/route-compat.json'
PLIST = '/Library/LaunchDaemons/net.opikvm.route-compat.plist'
STATE_DIR = '/private/var/db/opikvm-route-compat'
RECORD = STATE_DIR + '/ownership.json'
MANIFEST = STATE_DIR + '/installation.json'
LOCK = STATE_DIR + '/lock'
LABEL = 'net.opikvm.route-compat'
PYTHON = '/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9'


class TrustedFS:
    """Filesystem adapter. Alternate roots/UIDs exist only for fixture injection.

    Production always constructs TrustedFS() without options. Root-owned parents
    exclude concurrent unprivileged replacement; final opens also use NOFOLLOW.
    """
    def __init__(self, root='/', uid=0):
        self.root = Path(root)
        self.uid = uid

    def path(self, path):
        parts = Path(path).parts
        if not parts or parts[0] != '/' or '..' in parts:
            raise Refusal('invalid resource path')
        return self.root.joinpath(*parts[1:])

    def trust(self, path, directory=False):
        target = self.path(path)
        relative = target.relative_to(self.root)
        current = self.root
        for part in ('',) + relative.parts:
            if part:
                current = current / part
            st = current.lstat()
            if (st.st_uid != self.uid or stat.S_ISLNK(st.st_mode)
                    or st.st_mode & 0o022):
                raise Refusal('untrusted resource ownership or mode')
            if current != target or directory:
                if not stat.S_ISDIR(st.st_mode):
                    raise Refusal('resource parent is not a directory')
            elif not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise Refusal('resource is not a unique regular file')
        return target

    def exists(self, path):
        self.trust(str(Path(path).parent), directory=True)
        return os.path.lexists(self.path(path))

    def read(self, path):
        target = self.trust(path)
        fd = os.open(str(target), os.O_RDONLY | os.O_NOFOLLOW)
        try:
            st = os.fstat(fd)
            if (st.st_uid != self.uid or st.st_mode & 0o022
                    or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 2097152):
                raise Refusal('invalid resource file')
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                return stream.read(2097153)
        finally:
            os.close(fd)

    def sync_parent(self, path):
        fd = os.open(str(self.path(str(Path(path).parent))), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @staticmethod
    def identity(st):
        # Directory contents change during a transaction; its inode does not.
        token = (st.st_dev, st.st_ino, st.st_uid, st.st_mode)
        return token if stat.S_ISDIR(st.st_mode) else token + (st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    def token(self, path, directory=False):
        return self.identity(self.trust(path, directory=directory).lstat())

    def mkdir(self, path):
        self.trust(str(Path(path).parent), directory=True)
        os.mkdir(str(self.path(path)), 0o700)
        token = self.token(path, directory=True)
        self.sync_parent(path)
        return token

    def write(self, path, content, mode, exclusive=False):
        self.trust(str(Path(path).parent), directory=True)
        exists = self.exists(path)
        if exists:
            self.trust(path)
            if exclusive:
                raise Refusal('existing resource is not adopted')
        temporary = str(Path(path).parent / ('.route-' + uuid.uuid4().hex))
        fd = os.open(str(self.path(temporary)), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        try:
            os.fchmod(fd, mode)
            with os.fdopen(fd, 'wb', closefd=False) as stream:
                stream.write(content)
                stream.flush()
            os.fsync(fd)
            # Parent is non-writable by other users. Exclusive creation never
            # replaces an inode; hard-link publication is atomic on both OSes.
            if exclusive:
                os.link(str(self.path(temporary)), str(self.path(path)), follow_symlinks=False)
                os.unlink(str(self.path(temporary)))
            else:
                os.replace(str(self.path(temporary)), str(self.path(path)))
            self.sync_parent(path)
            return self.identity(os.fstat(fd))
        finally:
            os.close(fd)
            if os.path.lexists(self.path(temporary)):
                os.unlink(str(self.path(temporary)))

    def remove(self, path, token=None):
        self.trust(path)
        if token is not None and self.token(path) != token:
            raise Refusal('resource inode or state independently changed')
        os.unlink(str(self.path(path)))
        self.sync_parent(path)

    def rmdir(self, path, token=None):
        self.trust(path, directory=True)
        if token is not None and self.token(path, directory=True) != token:
            raise Refusal('resource directory independently changed')
        os.rmdir(str(self.path(path)))
        self.sync_parent(path)

    @contextlib.contextmanager
    def locked(self):
        directory = self.token(STATE_DIR, directory=True)
        # Only the admitted installer creates this resource; callers never
        # repair or adopt a missing lock during teardown or partial staging.
        self.trust(LOCK)
        fd = os.open(str(self.path(LOCK)), os.O_RDWR | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refusal('another compatibility operation is active') from None
            # A nonblocking contender may have opened an old inode just before
            # teardown unlinked it. Never operate under that orphaned lock.
            if (self.identity(os.fstat(fd)) != self.token(LOCK)
                    or directory != self.token(STATE_DIR, directory=True)):
                raise Refusal('compatibility lock independently changed')
            yield
        finally:
            os.close(fd)


def encoded(data):
    return (json.dumps(data, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')


def load_record(fs):
    return decode(fs.read(RECORD)) if fs.exists(RECORD) else None


def save_record(fs, record):
    fs.write(RECORD, encoded(record), 0o600)


class CommandRunner:
    """Fixed-argv adapter, per-command and aggregate deadlines, no ambient env.

    Normal-owner capture/inspection may use the existing application even when
    /Applications is admin-group writable. Root/mutation mode NEVER dispatches
    that application, regardless of injected trust or executable ancestry.
    """
    def __init__(self, trust=None, mutate=False, seconds=90):
        self.fs = TrustedFS()
        self.mutate = mutate
        self.trust = trust or self._trust
        self.deadline = time.monotonic() + seconds

    def _trust(self, executable):
        if self.mutate or executable != TAILSCALE:
            self.fs.trust(executable)
        else:
            # This exception is solely for unprivileged read-only inspection.
            if os.geteuid() == 0:
                self.fs.trust(executable)
                return
            path = Path(executable)
            for parent in [path] + list(path.parents):
                st = parent.lstat()
                if stat.S_ISLNK(st.st_mode) or st.st_uid != 0:
                    raise Refusal('untrusted inspection executable')
                if parent != Path('/Applications') and st.st_mode & 0o022:
                    raise Refusal('mutable inspection executable')

    def __call__(self, argv):
        if argv and argv[0] == TAILSCALE and (os.geteuid() == 0 or self.mutate):
            raise Refusal('Tailscale capture is unprivileged only')
        readonly = argv in ([TAILSCALE, 'status', '--json'],
                           ['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid'],
                           ['/usr/sbin/netstat', '-rna', '-f', 'inet'],
                           ['/sbin/route', '-n', 'get', '-inet', TARGET],
                           ['/sbin/route', '-n', 'get', '-inet6', PEER6])
        readonly = readonly or (len(argv) == 2 and argv[0] == '/sbin/ifconfig'
                                and re.fullmatch(r'utun[0-9]{1,5}', argv[1]) is not None)
        readonly = readonly or (len(argv) == 3 and argv[:2] == ['/sbin/ifconfig', '-v']
                                and re.fullmatch(r'utun[0-9]{1,5}', argv[2]) is not None)
        route_write = (len(argv) == 7 and argv[:2] == ['/sbin/route', '-n']
                       and argv[2] in ('add', 'delete')
                       and argv[3:6] == ['-host', TARGET, '-interface']
                       and re.fullmatch(r'utun[0-9]{1,5}', argv[6]) is not None)
        local_write = argv in ([ '/bin/launchctl', 'bootstrap', 'system', PLIST],
                              [ '/bin/launchctl', 'bootout', 'system/' + LABEL])
        local_read = argv in ([ '/bin/launchctl', 'print', 'system/' + LABEL],
                             [ '/usr/bin/plutil', '-lint', PLIST])
        if not (readonly or local_read or self.mutate and (route_write or local_write)):
            raise Refusal('command outside fixed compatibility scope')
        self.trust(argv[0])
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise Refusal('operation deadline exceeded')
        try:
            result = subprocess.run(argv, shell=False, cwd='/', timeout=min(8, remaining),
                                    env={'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LC_ALL': 'C', 'HOME': '/var/root', 'SHLVL': '1'},
                                    capture_output=True, text=True, encoding='utf-8', errors='strict',
                                    stdin=subprocess.DEVNULL)
        except (OSError, UnicodeError, subprocess.TimeoutExpired):
            raise Refusal('command unavailable or timed out') from None
        if result.returncode:
            raise CommandFailure(result.returncode)
        if result.stderr and (argv[0] in ('/usr/sbin/sysctl', '/usr/sbin/netstat')
                              or argv[:2] == ['/sbin/ifconfig', '-v']):
            raise Refusal('kernel metadata observation was incomplete')
        if len(result.stdout) > 2097152:
            raise Refusal('command response too large')
        return result.stdout


def verify_installation(fs):
    fs.trust(CONFIG_DIR, directory=True)
    fs.trust(STATE_DIR, directory=True)
    if (set(os.listdir(fs.path(CONFIG_DIR))) != {Path(CONFIG).name}
            or not set(os.listdir(fs.path(STATE_DIR))).issubset({Path(MANIFEST).name, Path(RECORD).name, Path(LOCK).name})):
        raise Refusal('unknown content in owned resource directory')
    manifest = decode(fs.read(MANIFEST))
    if (not isinstance(manifest, dict) or set(manifest) != {'version', 'phase', 'files'}
            or type(manifest['version']) is not int or manifest['version'] != 1
            or manifest['phase'] not in ('ready', 'installed')
            or not isinstance(manifest['files'], dict)
            or set(manifest['files']) != {CODE, CONFIG, PLIST}):
        raise Refusal('unrecognized installation manifest')
    for path, digest in manifest['files'].items():
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise Refusal('invalid installation digest')
        if hashlib.sha256(fs.read(path)).hexdigest() != digest:
            raise Refusal('installed resource changed')
    validate_config(decode(fs.read(CONFIG)))
    return manifest


def root_context():
    if sys.platform != 'darwin' or os.geteuid() != 0:
        raise Refusal('macOS root installation required')
    if os.path.abspath(__file__) != CODE or sys.executable != PYTHON or not sys.flags.isolated:
        raise Refusal('only the isolated installed root job may mutate routes')
    fs = TrustedFS()
    fs.trust(PYTHON)
    fs.trust(CODE)
    return fs


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args == ['capture']:
            if sys.platform != 'darwin' or os.geteuid() == 0 or not sys.stdin.isatty():
                raise Refusal('capture requires the normal owner TTY, without sudo')
            config = capture_identity(CommandRunner()([TAILSCALE, 'status', '--json']))
            print('Initial LOCAL pins for ' + PEER_FQDN + ': ' + encoded(config).decode('utf-8').strip(), file=sys.stderr)
            print('IDs are historical audit only. Runtime proves route/own IPs, not peer online, authentication or KVM readiness.', file=sys.stderr)
            print('Confirm these initial pins: type PIN INITIAL ROUTE', file=sys.stderr)
            if input() != 'PIN INITIAL ROUTE':
                raise Refusal('initial pins not confirmed')
            # stdout is exclusively bounded data, suitable for a private LOCAL file.
            print(encoded(config).decode('utf-8'), end='')
            return 0
        if args == ['inspect']:
            if sys.platform != 'darwin' or os.geteuid() == 0:
                raise Refusal('inspection requires an unprivileged macOS session')
            runner = CommandRunner()
            config = capture_identity(runner([TAILSCALE, 'status', '--json']))
            name, current = observe(runner, config)
            print(json.dumps({'status': 'verified-readonly', 'target': TARGET,
                              'tailscale_interface': name, 'effective_route': current}, sort_keys=True))
            return 0
        if args not in (['reconcile'], ['cleanup']):
            raise Refusal('use capture, inspect, reconcile or cleanup; no custom targets')
        fs = root_context()
        with fs.locked():
            verify_installation(fs)
            config = decode(fs.read(CONFIG))
            runner = CommandRunner(mutate=True)
            action = reconcile if args == ['reconcile'] else cleanup
            result = action(runner, config, load_record(fs), lambda record: save_record(fs, record))
            print(json.dumps({'status': result, 'target': TARGET,
                              'proof': 'kernel-route-and-pinned-own-ips-only',
                              'limitations': ['offline-peer-not-detected', 'same-ip-node-id-change-not-detected'],
                              'fresh_node_identity_verified': False, 'peer_online': None,
                              'server_authenticated': False, 'kvm_ready': False}, sort_keys=True))
        return 0
    except (Refusal, OSError, ValueError, TypeError, EOFError):
        print('Маршрут KVM: отказ; состояние не подтверждено. Проверьте локальную установку.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
