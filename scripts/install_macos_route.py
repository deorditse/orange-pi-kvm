#!/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9 -I
"""Owner-TTY installer, run from a pinned, root-owned read-once Git archive.

No sudo, Git, network fetch, package import, environment/credential discovery or
custom target options. The parent delivery workflow supplies and verifies the
archive; runtime executes only the independent installed helper. Python 3.9+.
Before sudo, the normal owner runs the helper's ``capture`` action in their TTY
and confirms initial pins with ``PIN INITIAL ROUTE``. The parent stages ONLY
those JSON bytes as archive-root ``route-compat-capture.json`` (private local
root-owned data, never Git); this installer reads that fixed relative path.
No capture producer or Tailscale application is executed by root.
"""
import contextlib
import hashlib
import os
import stat
import sys
import types
from pathlib import Path
import plistlib
import re


def plist_bytes(h):
    return plistlib.dumps({'Label': h.LABEL,
                          'ProgramArguments': [h.PYTHON, '-I', '-B', h.CODE, 'reconcile'],
                          'UserName': 'root', 'GroupName': 'wheel',
                          'WorkingDirectory': '/', 'RunAtLoad': True, 'StartInterval': 15,
                          'ProcessType': 'Background', 'ExitTimeOut': 10,
                          'EnvironmentVariables': {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
                                                   'LC_ALL': 'C', 'HOME': '/var/root', 'SHLVL': '1'}},
                         fmt=plistlib.FMT_XML, sort_keys=True)


def registered(h, runner):
    try:
        text = runner(['/bin/launchctl', 'print', 'system/' + h.LABEL])
    except h.CommandFailure as error:
        if error.returncode == 113:  # launchctl's explicit 'service not found'
            return False
        raise
    paths = re.findall(r'^\s*path = (.+)$', text, re.MULTILINE)
    programs = re.findall(r'^\s*program = (.+)$', text, re.MULTILINE)
    if paths != [h.PLIST] or programs != [h.PYTHON]:
        raise h.Refusal('unrecognized launchd registration')
    return True


def install(h, fs, runner, source, config):
    # Dependency injection is for offline fixtures; the CLI always uses fixed
    # production adapters and a source snapshot read exactly once after trust.
    compile(source, h.CODE, 'exec')
    for path in (h.CODE, h.PLIST, h.CONFIG_DIR, h.STATE_DIR):
        if fs.exists(path):
            raise h.Refusal('existing installation resources are never adopted')
    h.validate_config(config)
    name, current = h.observe(runner, config)
    if not h.direct_host(current, name) and not h.replaceable(current):
        raise h.Refusal('foreign or ambiguous route')
    if registered(h, runner):
        raise h.Refusal('launchd label already exists')
    files = {h.CODE: source, h.CONFIG: h.encoded(config), h.PLIST: plist_bytes(h)}
    manifest = {'version': 1, 'phase': 'ready',
                'files': {path: hashlib.sha256(content).hexdigest() for path, content in files.items()}}
    expected = dict(files)
    expected.update({h.MANIFEST: h.encoded(manifest), h.LOCK: b''})
    # Atomic admission: a failed first creation owns nothing to roll back.
    owned_dirs = {h.CONFIG_DIR: fs.mkdir(h.CONFIG_DIR)}
    owned_files = {}
    def verify_creation():
        for path, token in owned_dirs.items():
            if fs.token(path, directory=True) != token:
                raise h.Refusal('created directory independently changed')
        for path, token in owned_files.items():
            if fs.token(path) != token:
                raise h.Refusal('created resource independently changed')
    # Keep one lock through staging, registration and either rollback path.
    with contextlib.ExitStack() as locks:
        try:
            owned_dirs[h.STATE_DIR] = fs.mkdir(h.STATE_DIR)
            owned_files[h.LOCK] = fs.write(h.LOCK, b'', 0o600, exclusive=True)
            locks.enter_context(fs.locked())
            for path, content in files.items():
                owned_files[path] = fs.write(path, content, 0o644 if path == h.PLIST else 0o600, exclusive=True)
            owned_files[h.MANIFEST] = fs.write(h.MANIFEST, h.encoded(manifest), 0o600, exclusive=True)
        except Exception:
            try:
                # A returned creation token, not matching bytes, proves ownership.
                # Unknown publication/fsync outcomes retain the admission barrier.
                for path, content in expected.items():
                    if os.path.lexists(fs.path(path)):
                        if path not in owned_files or fs.token(path) != owned_files[path] or fs.read(path) != content:
                            raise h.Refusal('staged resource independently changed')
                for path in (h.STATE_DIR, h.CONFIG_DIR):
                    if os.path.lexists(fs.path(path)) and (path not in owned_dirs or
                            fs.token(path, directory=True) != owned_dirs[path]):
                        raise h.Refusal('staged directory independently changed')
                for path, token in owned_files.items():
                    fs.remove(path, token)
                for path in (h.STATE_DIR, h.CONFIG_DIR):
                    if path in owned_dirs:
                        fs.rmdir(path, owned_dirs[path])
            except Exception:
                print('Откат файлов KVM не завершён: требуется локальная проверка.', file=sys.stderr)
            raise
        try:
            verify_creation()
            h.verify_installation(fs)
            runner(['/usr/bin/plutil', '-lint', h.PLIST])
            h.reconcile(runner, config, None, lambda record: save_owned_record(h, fs, owned_files, record))
            runner(['/bin/launchctl', 'bootstrap', 'system', h.PLIST])
            if not registered(h, runner):
                raise h.Refusal('launchd registration not confirmed')
            verify_creation()
            owned_files[h.MANIFEST] = fs.write(h.MANIFEST, h.encoded(dict(manifest, phase='installed')), 0o600)
            h.verify_installation(fs)
        except Exception:
            try:
                verify_creation()
                h.verify_installation(fs)
                stop(h, runner)
                h.cleanup(runner, config, h.load_record(fs), lambda record: save_owned_record(h, fs, owned_files, record))
                remove_resources(h, fs, owned_files, owned_dirs)
            except Exception:
                # Never erase pending evidence or mask the primary failure.
                print('Откат KVM не завершён: локальные файлы и запись владения сохранены.', file=sys.stderr)
            raise
    return 'installed'


def stop(h, runner):
    if registered(h, runner):
        runner(['/bin/launchctl', 'bootout', 'system/' + h.LABEL])
    if registered(h, runner):
        raise h.Refusal('launchd removal not confirmed')


def save_owned_record(h, fs, files, record):
    if h.RECORD in files:
        if fs.token(h.RECORD) != files[h.RECORD]:
            raise h.Refusal('ownership journal independently changed')
    elif fs.exists(h.RECORD):
        raise h.Refusal('unowned journal is not adopted')
    files[h.RECORD] = fs.write(h.RECORD, h.encoded(record), 0o600, exclusive=h.RECORD not in files)


def verify_tokens(h, fs, files, directories):
    if fs.exists(h.RECORD) and h.RECORD not in files:
        raise h.Refusal('unowned journal is not adopted')
    for path, token in files.items():
        if fs.token(path) != token:
            raise h.Refusal('resource inode or state independently changed')
    for path, token in directories.items():
        if fs.token(path, directory=True) != token:
            raise h.Refusal('resource directory independently changed')


def remove_resources(h, fs, files, directories):
    verify_tokens(h, fs, files, directories)
    for path in (h.CONFIG, h.PLIST, h.RECORD, h.MANIFEST, h.LOCK):
        if path in files:
            fs.remove(path, files[path])
    fs.rmdir(h.STATE_DIR, directories[h.STATE_DIR])
    fs.remove(h.CODE, files[h.CODE])
    # CONFIG_DIR is the install admission barrier. No old-generation work or
    # path-based postcheck may run after releasing it: a new install may start.
    for path in (h.CODE, h.PLIST, h.STATE_DIR):
        if fs.exists(path):
            raise h.Refusal('resource removal not confirmed')
    fs.rmdir(h.CONFIG_DIR, directories[h.CONFIG_DIR])


def uninstall(h, fs, runner):
    admission = fs.token(h.CONFIG_DIR, directory=True)
    generation = fs.token(h.LOCK)
    h.verify_installation(fs)
    with fs.locked():
        if (fs.token(h.CONFIG_DIR, directory=True) != admission
                or fs.token(h.LOCK) != generation):
            raise h.Refusal('installation generation independently changed')
        h.verify_installation(fs)
        files = {path: fs.token(path) for path in (h.CODE, h.CONFIG, h.PLIST, h.MANIFEST, h.LOCK)}
        if fs.exists(h.RECORD):
            files[h.RECORD] = fs.token(h.RECORD)
        directories = {path: fs.token(path, directory=True) for path in (h.CONFIG_DIR, h.STATE_DIR)}
        stop(h, runner)
        verify_tokens(h, fs, files, directories)
        config = h.decode(fs.read(h.CONFIG))
        h.cleanup(runner, config, h.load_record(fs), lambda record: save_owned_record(h, fs, files, record))
        remove_resources(h, fs, files, directories)
    return 'removed'



def read_trusted(path):
    # Bootstrap trust before executing even the neighboring helper. Do not use
    # resolve(): a symlink is a refusal, not an invitation to choose a new path.
    path = Path(os.path.abspath(str(path)))
    for item in list(reversed(path.parents)) + [path]:
        st = item.lstat()
        if st.st_uid != 0 or st.st_mode & 0o022 or stat.S_ISLNK(st.st_mode):
            raise PermissionError('untrusted archive path')
        if item != path and not stat.S_ISDIR(st.st_mode):
            raise PermissionError('invalid archive ancestor')
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if (st.st_uid != 0 or st.st_mode & 0o022 or st.st_nlink != 1
                or not stat.S_ISREG(st.st_mode) or st.st_size > 2097152):
            raise PermissionError('invalid snapshot file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read(2097153)
    finally:
        os.close(fd)


def load_snapshot():
    this_file = Path(os.path.abspath(__file__))
    read_trusted(this_file)
    source_path = this_file.parents[1] / 'src/opikvm/workstation_route.py'
    source = read_trusted(source_path)
    h = types.ModuleType('_trusted_route_snapshot')
    h.__file__ = str(source_path)
    exec(compile(source, str(source_path), 'exec'), h.__dict__)
    return h, source


def load_capture(h):
    # Private LOCAL data staged by the owner launcher, never part of Git.
    raw = read_trusted(Path(os.path.abspath(__file__)).parents[1] / 'route-compat-capture.json')
    if len(raw) > 4096:
        raise h.Refusal('capture data too large')
    config = h.decode(raw.decode('utf-8'))
    h.validate_config(config)
    return config


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args not in (['install'], ['uninstall']):
            raise PermissionError('only install or uninstall is accepted')
        if (sys.platform != 'darwin' or os.geteuid() != 0 or not sys.stdin.isatty()
                or not sys.flags.isolated
                or sys.executable != '/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9'):
            raise PermissionError('owner macOS root TTY and isolated trusted Python required')
        # The parent must have independently verified the accepted archive SHA.
        # This command neither reads source Git metadata nor fetches anything.
        h, source = load_snapshot()
        fs = h.TrustedFS()
        fs.trust(h.PYTHON)
        runner = h.CommandRunner(mutate=True, seconds=180)
        if args == ['install']:
            config = load_capture(h)
            for executable in ('/sbin/route', '/sbin/ifconfig', '/bin/launchctl', '/usr/bin/plutil'):
                runner.trust(executable)
            result = install(h, fs, runner, source, config)
        else:
            result = uninstall(h, fs, runner)
        print('Маршрут KVM: ' + ('установлен и проверен.' if result == 'installed' else 'удалён.'))
        return 0
    except Exception:
        # Never echo command output, source paths or local identity into logs.
        print('Маршрут KVM: отказ. Нужны доверенный root-снимок, локальный TTY и подтверждённое состояние.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
