"""Executable ownership contract for the approved first-stage API."""
import ast
import collections
import importlib
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'src' / 'opikvm'
INVENTORY = {
    'onboarding': [
        ('GET', '/api/auth/session'), ('POST', '/api/auth/login'),
        ('POST', '/api/auth/password'), ('POST', '/api/auth/logout'),
        ('GET', '/api/bootstrap/status'), ('POST', '/api/bootstrap/complete'),
        ('POST', '/api/setup/bootstrap'), ('GET', '/api/setup/status'),
        ('POST', '/api/setup/verify'), ('GET', '/api/network/scan'),
        ('GET', '/api/setup/update/status'), ('POST', '/api/setup/update/check'),
        ('POST', '/api/setup/update/continue'),
        ('POST', '/api/network/connect'), ('GET', '/api/network/transaction'),
        ('GET', '/api/network/transactions/{transaction}'), ('GET', '/api/tailscale/status'),
        ('POST', '/api/tailscale/login'), ('GET', '/api/tailscale/login-url'),
        ('POST', '/api/tailscale/key')],
    'control': [
        ('GET', '/api/settings'), ('POST', '/api/settings'),
        ('POST', '/api/settings/credentials'), ('POST', '/api/settings/hostname'),
        ('GET', '/api/updates/status'), ('POST', '/api/video/settings'),
        ('POST', '/api/system/restart'), ('POST', '/api/system/reboot'),
        ('GET', '/stream.mjpeg'), ('WEBSOCKET', '/ws/input'),
        ('POST', '/api/setup/complete')],
    'common': [('GET', '/'), ('GET', '/app.js'), ('GET', '/style.css'),
               ('GET', '/healthz'), ('GET', '/api/status')],
}
MUTABLE = {'settings', 'state_store', 'auth', 'sessions', 'login_limiter', 'network',
           'tailscale', 'helper', 'video', 'hid', 'verified_generation',
           'input_session_lock', 'input_session_active'}
OWNERS = ('runtime', 'access', 'onboarding', 'control', 'common')
ROUTE_METHODS = {'get', 'post', 'put', 'patch', 'delete', 'head', 'options',
                 'websocket', 'api_route', 'route'}


def import_paths(node, relative):
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    package = ['opikvm', 'api'] if relative.startswith('api/') else ['opikvm']
    prefix = package[:len(package) - node.level + 1] if node.level else []
    module = '.'.join(prefix + ([node.module] if node.module else []))
    return [module + '.' + alias.name for alias in node.names]


def qualified_name(node, bindings):
    if isinstance(node, ast.Name):
        return bindings.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        return qualified_name(node.value, bindings) + '.' + node.attr
    return ''


def import_bindings(tree, relative):
    bindings = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias, path in zip(node.names, import_paths(node, relative)):
                local = alias.asname or (alias.name.split('.')[0] if isinstance(node, ast.Import) else alias.name)
                bindings[local] = (path if alias.asname or isinstance(node, ast.ImportFrom)
                                   else path.split('.')[0])
        elif isinstance(node, ast.Assign):
            path = qualified_name(node.value, bindings)
            if path:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        bindings[target.id] = path
    return bindings


def runtime_reference_name(path):
    for module in ('runtime', 'opikvm.api.runtime'):
        if path == module:
            return True
        if path.startswith(module + '.'):
            field, _, remainder = path[len(module) + 1:].partition('.')
            if field == 'settings' and remainder and '.' not in remainder and not remainder.startswith('__'):
                return False  # immutable configuration scalar, not the settings object
            return field in MUTABLE
    return False


def copies_runtime_value(value, bindings=None):
    bindings = bindings or {}
    if isinstance(value, (ast.Name, ast.Attribute)):
        return runtime_reference_name(qualified_name(value, bindings))
    if isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.BoolOp)):
        return any(copies_runtime_value(item, bindings)
                   for item in (value.values if isinstance(value, ast.BoolOp) else value.elts))
    if isinstance(value, ast.Dict):
        return any(copies_runtime_value(item, bindings) for item in value.keys + value.values)
    if isinstance(value, ast.Subscript):
        return copies_runtime_value(value.value, bindings)
    if isinstance(value, ast.IfExp):
        return any(copies_runtime_value(item, bindings) for item in (value.body, value.orelse))
    if isinstance(value, ast.BinOp):
        return any(copies_runtime_value(item, bindings) for item in (value.left, value.right))
    if isinstance(value, ast.Call):
        function = qualified_name(value.func, bindings)
        if function in {'str', 'bool', 'int', 'float', 'repr', 'len', 'id',
                        'builtins.str', 'builtins.bool', 'builtins.int', 'builtins.float',
                        'builtins.repr', 'builtins.len', 'builtins.id'}:
            return False
        if function in {'getattr', 'builtins.getattr'} and len(value.args) >= 2:
            field = value.args[1]
            if isinstance(field, ast.Constant) and isinstance(field.value, str):
                base = qualified_name(value.args[0], bindings)
                if base in {'runtime', 'opikvm.api.runtime', 'runtime.settings',
                            'opikvm.api.runtime.settings'}:
                    return runtime_reference_name(base + '.' + field.value)
        # A wrapper retaining an explicit shared argument is an alias unless
        # proven scalar above. A method result (network.status()) is a snapshot.
        return any(copies_runtime_value(item, bindings)
                   for item in value.args + [kw.value for kw in value.keywords])
    # Comparisons, await results and literal data do not retain the client.
    return False


def route_method(node, bindings):
    receiver, _, method = qualified_name(node, bindings).rpartition('.')
    if method in ROUTE_METHODS and (receiver in {'router', 'app'} or receiver.endswith('.router')):
        return method
    return None


def check_tree(root):
    """Inspect effective Python syntax, not comments or filename/prefix heuristics."""
    errors = []
    required = ['app.py', 'api/__init__.py'] + ['api/' + name + '.py' for name in OWNERS]
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        return ['physical domains missing: ' + ', '.join(missing)]
    unexpected = sorted(str(path.relative_to(root)) for path in (root / 'api').rglob('*.py')
                        if str(path.relative_to(root)) not in required)
    if unexpected:
        errors.append('unexpected API owner: ' + ', '.join(unexpected))
    seen = []
    for relative in required:
        owner = Path(relative).stem
        tree = ast.parse((root / relative).read_text(), filename=relative)
        bindings = import_bindings(tree, relative)
        decorators = {id(decorator) for function in ast.walk(tree)
                      if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
                      for decorator in function.decorator_list if isinstance(decorator, ast.Call)}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                module = getattr(node, 'module', '') or ''
                names = [alias.name for alias in node.names]
                paths = import_paths(node, relative)
                parts = {part for path in paths for part in path.split('.')}
                allowed = {'runtime': set(), 'access': {'runtime'},
                           'onboarding': {'runtime', 'access'},
                           'control': {'runtime', 'access'},
                           'common': {'runtime', 'access'}, '__init__': set()}
                dependencies = {path.split('.')[2] for path in paths
                                if path.startswith('opikvm.api.')}
                if owner != 'app' and (any(path == 'opikvm.app' or path.startswith('opikvm.app.')
                                           for path in paths)
                                       or dependencies - allowed.get(owner, set())):
                    errors.append('forbidden backimport: ' + relative)
                if isinstance(node, ast.ImportFrom) and (parts & MUTABLE or module.endswith('runtime')):
                    if any(name in MUTABLE or name == '*' for name in names):
                        errors.append('mutable import: ' + relative)
                if any(alias.asname and ('runtime' in alias.name.split('.') or alias.name == 'runtime')
                       for alias in node.names):
                    errors.append('runtime alias: ' + relative)
                if parts & {'sys', 'importlib'}:
                    errors.append('dynamic module indirection: ' + relative)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {'add_api_route', 'add_api_websocket_route', 'add_route', 'add_websocket_route'}:
                    errors.append('imperative route: ' + relative)
            if isinstance(node, ast.Call):
                function = qualified_name(node.func, bindings)
                if route_method(node.func, bindings) and id(node) not in decorators:
                    errors.append('imperative route: ' + relative)
                routing = (route_method(node.func, bindings) or function.endswith('APIRouter')
                           or function.endswith('.include_router'))
                if routing:
                    for kw in node.keywords:
                        if kw.arg is None:
                            errors.append('dynamic routing kwargs: ' + relative)
                        if kw.arg == 'prefix' and not (isinstance(kw.value, ast.Constant) and kw.value.value == ''):
                            errors.append('router prefix: ' + relative)
                if function in {'getattr', 'builtins.getattr'} and node.args:
                    receiver = qualified_name(node.args[0], bindings)
                    if receiver in {'router', 'app'} or receiver.endswith('.router'):
                        errors.append('dynamic route alias: ' + relative)
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                if route_method(node.value, bindings):
                    errors.append('route alias: ' + relative)
            if isinstance(node, ast.ClassDef) and owner not in {'onboarding', 'control'}:
                if any(qualified_name(base, bindings) in {'BaseModel', 'pydantic.BaseModel',
                                                         'pydantic.v1.BaseModel', 'pydantic.main.BaseModel'}
                       for base in node.bases):
                    errors.append('model outside domain: ' + relative)
            if owner != 'runtime' and isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                if copies_runtime_value(node.value, bindings):
                    errors.append('mutable shadow: ' + relative)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in {'__getattr__', '__setattr__'}:
                    errors.append('dynamic module indirection: ' + relative)
                for decorator in node.decorator_list:
                    if not isinstance(decorator, ast.Call):
                        continue
                    method = route_method(decorator.func, bindings)
                    if method is None:
                        continue
                    if owner not in INVENTORY:
                        errors.append('handler outside domain: ' + relative)
                    paths = ([decorator.args[0]] if decorator.args else []) + [
                        kw.value for kw in decorator.keywords if kw.arg == 'path']
                    if (len(paths) != 1 or not isinstance(paths[0], ast.Constant)
                            or not isinstance(paths[0].value, str)):
                        errors.append('nonliteral route: ' + relative)
                        continue
                    methods = [method.upper()]
                    if method in {'api_route', 'route'}:
                        methods = ['GET']
                        for kw in decorator.keywords:
                            if kw.arg == 'methods':
                                try:
                                    methods = ast.literal_eval(kw.value)
                                except (ValueError, TypeError, SyntaxError):
                                    methods = None
                        if (not isinstance(methods, (list, tuple, set)) or not methods
                                or not all(isinstance(verb, str) for verb in methods)):
                            errors.append('nonliteral methods: ' + relative)
                            continue
                    for verb in methods:
                        seen.append((owner, verb.upper(), paths[0].value))
            if owner != 'runtime' and isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in MUTABLE:
                errors.append('mutable shadow: ' + relative + ':' + node.id)
            if owner != 'runtime' and isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and node.attr in MUTABLE:
                if not isinstance(node.value, ast.Name) or node.value.id != 'runtime':
                    errors.append('mutable shadow: ' + relative + ':' + node.attr)
        if owner == 'app':
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    errors.append('model in composition')
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name not in {'invalid_request'}:
                        errors.append('handler in composition: ' + node.name)
        if owner == 'runtime':
            bound = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            if not MUTABLE <= bound:
                errors.append('runtime ownership missing: ' + ', '.join(sorted(MUTABLE - bound)))
    expected = collections.Counter((owner, method, path) for owner, routes in INVENTORY.items() for method, path in routes)
    actual = collections.Counter(seen)
    if actual != expected:
        errors.append('route inventory/owner mismatch: missing=' + repr(list((expected - actual).elements()))
                      + ' extra=' + repr(list((actual - expected).elements())))
    return errors


def synthetic_policy_tree(root):
    """AST-only fixture: actual application import is tested separately."""
    (root / 'api').mkdir(parents=True)
    (root / 'app.py').write_text('def invalid_request(): pass\n')
    (root / 'api/__init__.py').write_text('')
    (root / 'api/runtime.py').write_text(''.join(name + ' = None\n' for name in sorted(MUTABLE)))
    (root / 'api/access.py').write_text('from . import runtime\n')
    for owner, routes in INVENTORY.items():
        source = 'from . import runtime, access\n'
        for i, (method, path) in enumerate(routes):
            source += '@router.' + method.lower() + '(' + repr(path) + ')\n'
            source += 'def fixture_' + str(i) + '(): pass\n'
        (root / 'api' / (owner + '.py')).write_text(source)


class RouteArchitectureTests(unittest.TestCase):
    def test_registration_representations_fail_closed(self):
        additions = ["router.get('/extra')(fixture_0)\n",
                     "register = router.get\n@register('/extra')\ndef extra(): pass\n",
                     "register = getattr(router, 'get')\n@register('/extra')\ndef extra(): pass\n",
                     "router.api_route('/extra', methods=['POST'])(fixture_0)\n",
                     "router = APIRouter(prefix='/unexpected')\n",
                     "router.include_router(other, prefix='/unexpected')\n"]
        for extra in additions:
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as td:
                root = Path(td) / 'opikvm'
                synthetic_policy_tree(root)
                self.assertEqual(check_tree(root), [])
                path = root / 'api/control.py'
                path.write_text(path.read_text() + extra)
                self.assertTrue(check_tree(root), 'accepted hidden registration: ' + extra)

    def test_keyword_route_paths_match_positional_declarations(self):
        for replacement in ["@router.get(path='/api/settings')",
                            "@router.api_route(path='/api/settings', methods=['get'])"]:
            with self.subTest(replacement=replacement), tempfile.TemporaryDirectory() as td:
                root = Path(td) / 'opikvm'
                synthetic_policy_tree(root)
                path = root / 'api/control.py'
                path.write_text(path.read_text().replace("@router.get('/api/settings')", replacement))
                self.assertEqual(check_tree(root), [])

    def test_reference_copy_expression_variants(self):
        references = ['runtime.hid or None', 'runtime.hid if enabled else None',
                      '[runtime.hid][0]', '(runtime.hid,)[0]',
                      "{'device': runtime.hid}['device']", 'dict(device=runtime.hid)',
                      "getattr(runtime, 'hid')", 'opikvm.api.runtime.hid',
                      'next(iter([runtime.hid]))', 'identity(runtime.hid)',
                      '{runtime.hid: None}', '[runtime.hid] + []', 'vars(runtime)']
        for expression in references:
            with self.subTest(expression=expression):
                self.assertTrue(copies_runtime_value(ast.parse(expression, mode='eval').body))
        for expression in ['runtime.network.status()', 'runtime.verified_generation == generation',
                           'bool(runtime.hid)', 'runtime.settings.video_fps',
                           "getattr(runtime.settings, 'video_fps')"]:
            with self.subTest(snapshot=expression):
                self.assertFalse(copies_runtime_value(ast.parse(expression, mode='eval').body))

    def test_physical_domains_and_source_ownership(self):
        self.assertEqual(check_tree(ROOT), [])

    def test_assembled_inventory_and_unique_endpoint_owners(self):
        self.assertEqual(check_tree(ROOT), [])
        app = importlib.import_module('opikvm.app').app
        actual = []
        for route in app.routes:
            owner = route.endpoint.__module__
            methods = route.methods if hasattr(route, 'methods') else {'WEBSOCKET'}
            actual.extend((owner, method, route.path) for method in methods)
        expected = [('opikvm.api.' + owner, method, path)
                    for owner, routes in INVENTORY.items() for method, path in routes]
        self.assertEqual(collections.Counter(actual), collections.Counter(expected))
        self.assertEqual(len(actual), sum(len(routes) for routes in INVENTORY.values()))

    def test_checker_rejects_permanent_adversarial_fixtures(self):
        self.assertEqual(check_tree(ROOT), [])
        # Every mutation is parsed and cleaned independently, even on an assertion failure.
        fixtures = [
            *[('reference_form_' + str(i), 'control', '',
               '\nimport opikvm.api.runtime\nenabled = True\n'
               'def identity(value): return value\n'
               'cached = ' + expression + '\n', 'mutable shadow')
              for i, expression in enumerate([
                  'runtime.hid or None', 'runtime.hid if enabled else None',
                  '[runtime.hid][0]', '(runtime.hid,)[0]',
                  "{'device': runtime.hid}['device']", 'dict(device=runtime.hid)',
                  "getattr(runtime, 'hid')", 'opikvm.api.runtime.hid',
                  'next(iter([runtime.hid]))', 'identity(runtime.hid)',
                  '{runtime.hid: None}', '[runtime.hid] + []', 'vars(runtime)'])],
            *[(name, 'access', '', '\n' + source + '\nclass WrongOwner(Body): pass\n',
               'model outside domain') for name, source in [
                   ('aliased_model', 'from pydantic import BaseModel as Body'),
                   ('qualified_model', 'import pydantic\nBody = pydantic.BaseModel'),
                   ('qualified_model_alias', 'import pydantic as pd\nBody = pd.BaseModel'),
                   ('qualified_v1_model', 'import pydantic.v1 as pd\nBody = pd.BaseModel'),
               ]],
            ('direct_qualified_model', 'access', '',
             '\nimport pydantic as pd\nclass WrongOwner(pd.BaseModel): pass\n', 'model outside domain'),
            *[(name, owner, '', '\n' + source + '\n', 'forbidden backimport')
              for name, owner, source in [
                  ('qualified_app', 'runtime', 'import opikvm.app'),
                  ('qualified_domain', 'access', 'import opikvm.api.control as commands'),
                  ('relative_domain', 'runtime', 'from .control import router as commands'),
                  ('absolute_from', 'access', 'from opikvm.api.control import router'),
                  ('sibling_domain', 'onboarding', 'from . import control'),
                  ('sibling_qualified', 'control', 'import opikvm.api.onboarding'),
                  ('runtime_access', 'runtime', 'from . import access'),
                  ('router_app', 'common', 'from .. import app as composition'),
              ]],
            ('missing', 'onboarding', "@router.get('/api/auth/session')", '', 'inventory/owner'),
            ('extra', 'onboarding', '', "\n@router.get('/api/setup/extra')\ndef extra(): pass\n", 'inventory/owner'),
            ('duplicate', 'control', '', "\n@router.post('/api/system/reboot')\ndef duplicate(): pass\n", 'inventory/owner'),
            ('misowned', 'common', '', "\n@router.get('/api/settings')\ndef wrong(): pass\n", 'inventory/owner'),
            ('operational_setup', 'onboarding', '', "\n@router.post('/api/setup/complete')\ndef wrong(): pass\n", 'inventory/owner'),
            ('backimport', 'runtime', '', '\nfrom opikvm.api import control\n', 'forbidden backimport'),
            ('comment_shadow', 'access', '', '\n# from . import runtime\nfrom opikvm import app\n', 'forbidden backimport'),
            ('mutable_import', 'control', '', '\nfrom .runtime import verified_generation\n', 'mutable import'),
            ('mutable_shadow', 'common', '', '\nverified_generation = None\n', 'mutable shadow'),
            ('mutable_copy', 'control', '', '\ncopied_hid = runtime.hid\n', 'mutable shadow'),
            ('runtime_alias', 'control', '', '\nfrom . import runtime as copied_runtime\n', 'runtime alias'),
            ('model_owner', 'access', '', '\nfrom pydantic import BaseModel\nclass SecretRequest(BaseModel): pass\n', 'model outside domain'),
            ('imperative_route', 'app', '', "\napp.add_api_route('/api/setup/extra', invalid_request)\n", 'imperative route'),
            ('composition_handler', 'app', '', "\n@app.get('/api/setup/extra')\ndef extra(): pass\n", 'handler outside domain'),
        ]
        for name, owner, old, new, reason in fixtures:
            with self.subTest(fixture=name):
                temporary = tempfile.TemporaryDirectory()
                try:
                    root = Path(temporary.name) / 'opikvm'
                    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns('__pycache__'))
                    path = root / ('app.py' if owner == 'app' else 'api/' + owner + '.py')
                    source = path.read_text()
                    if old:
                        self.assertIn(old, source)
                        source = source.replace(old, new, 1)
                    else:
                        source += new
                    path.write_text(source)
                    if name in {'misowned', 'operational_setup'}:
                        original_owner = root / 'api/control.py'
                        declaration = ("@router.get('/api/settings')" if name == 'misowned'
                                       else '@router.post("/api/setup/complete")')
                        original_source = original_owner.read_text()
                        self.assertIn(declaration, original_source)
                        original_owner.write_text(original_source.replace(declaration, '', 1))
                    errors = check_tree(root)
                    self.assertTrue(any(reason in error for error in errors), errors)
                finally:
                    temporary.cleanup()
                self.assertFalse(Path(temporary.name).exists())
        self.assertEqual(check_tree(ROOT), [])
        temporary = tempfile.TemporaryDirectory()
        try:
            root = Path(temporary.name) / 'opikvm'
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns('__pycache__'))
            (root / 'api/extra.py').write_text("from fastapi import APIRouter\nrouter = APIRouter()\n")
            self.assertTrue(any('unexpected API owner' in error for error in check_tree(root)))
        finally:
            temporary.cleanup()
        self.assertFalse(Path(temporary.name).exists())
        self.assertEqual(check_tree(ROOT), [])


if __name__ == '__main__':
    unittest.main()
