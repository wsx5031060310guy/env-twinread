"""Read a file using installed .env parsers."""

import ast
import json
from importlib.metadata import version
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from dotenv import dotenv_values


NODE_SCRIPT = '''const fs = require("fs");
const util = require("util");
if (!util.parseEnv) { console.log(JSON.stringify({missing: process.version})); process.exit(0); }
console.log(JSON.stringify({version: process.version, values: util.parseEnv(fs.readFileSync(process.argv[1], "utf8"))}));'''
DOTENV_SCRIPT = '''const fs = require("fs");
let resolved;
try { resolved = require.resolve("dotenv", {paths: [require("path").dirname(process.argv[1]), process.cwd(), process.env.ENV_TWINREAD_NODE_CACHE]}); }
catch (_) { console.log(JSON.stringify({missing: true})); process.exit(0); }
const dotenv = require(resolved);
console.log(JSON.stringify({version: require(require("path").join(require("path").dirname(require("path").dirname(resolved)), "package.json")).version,
  values: dotenv.parse(fs.readFileSync(process.argv[1]))}));'''


def _run(args, env=None):
    return subprocess.run(args, capture_output=True, text=True, encoding='utf-8',
                          timeout=30, check=False, env=env)


def _first_error(process):
    return next((line for line in process.stderr.splitlines() if line.strip()),
                'parser failed')


def _safe_error(raw, path, parser):
    if parser == 'kubectl':
        duplicate = re.search(r'cannot add key "([^"\n]+)", another key by that name already exists', raw)
        if duplicate:
            return f'duplicate key {duplicate.group(1)}'
        invalid = re.search(r'("(?:\\.|[^"\\])*") is not a valid key name', raw)
        if invalid:
            try:
                # kubectl uses Go %q, which includes escapes such as \v and \a.
                key = ast.literal_eval(invalid.group(1))
                with path.open(encoding='utf-8-sig', errors='replace', newline='') as source:
                    for number, line in enumerate(source.read().split('\n'), 1):
                        if line.removesuffix('\r').lstrip().split('=', 1)[0] == key:
                            return f'invalid key name at line {number}'
            except (ValueError, SyntaxError, OSError):
                pass
            return 'invalid key name'
    return 'failed (rerun with --show-values to see the message)'


def _error(raw, path, parser, detected_version=None):
    result = {'status': 'error', 'error': _safe_error(raw, path, parser), 'raw_error': raw[:300]}
    if detected_version:
        result['version'] = detected_version
    return result


def parse(name, path):
    path = Path(path).resolve()
    if name == 'python-dotenv':
        try:
            return {'status': 'ok', 'version': version('python-dotenv'),
                    'values': dict(dotenv_values(path))}
        except (OSError, UnicodeError, ValueError) as exc:
            return _error(str(exc), path, name, version('python-dotenv'))
    if name in ('node', 'dotenv'):
        if not shutil.which('node'):
            return {'status': 'skipped', 'reason': 'node not found'}
        script = NODE_SCRIPT if name == 'node' else DOTENV_SCRIPT
        try:
            env = None
            if name == 'dotenv':
                env = os.environ.copy()
                cache = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
                env['ENV_TWINREAD_NODE_CACHE'] = str(cache / 'env-twinread' / 'node')
            result = _run(['node', '-e', script, str(path)], env=env)
            if result.returncode:
                return _error(_first_error(result), path, name)
            data = json.loads(result.stdout)
            if 'missing' in data:
                reason = (f"node {data['missing']} has no util.parseEnv" if name == 'node'
                          else 'not installed (run env-twinread --install-js, or run from a project that has it)')
                return {'status': 'skipped', 'reason': reason}
            return {'status': 'ok', 'version': data['version'], 'values': data['values']}
        except (subprocess.TimeoutExpired, ValueError, OSError) as exc:
            return _error(str(exc), path, name)
    if name == 'compose':
        if not shutil.which('docker'):
            return {'status': 'skipped', 'reason': 'docker not found'}
        try:
            version_result = _run(['docker', 'compose', 'version', '--short'])
            if version_result.returncode:
                return {'status': 'skipped', 'reason': 'docker compose unavailable'}
            detected_version = version_result.stdout.strip()
            with tempfile.TemporaryDirectory() as directory:
                yaml = Path(directory) / 'compose.yaml'
                yaml.write_text('services:\n  s:\n    image: scratch\n    env_file: ' + json.dumps(str(path).replace('$', '$$')) + '\n')
                result = _run(['docker', 'compose', '-f', str(yaml), '--project-directory',
                               directory, 'config', '--format', 'json'])
            if result.returncode:
                return _error(_first_error(result), path, name, detected_version)
            values = json.loads(result.stdout)['services']['s'].get('environment') or {}
            return {'status': 'ok', 'version': detected_version,
                    'values': {key: value.replace('$$', '$') if isinstance(value, str) else value
                               for key, value in values.items()}}
        except (subprocess.TimeoutExpired, ValueError, OSError, KeyError) as exc:
            return _error(str(exc), path, name)
    if name == 'kubectl':
        if not shutil.which('kubectl'):
            return {'status': 'skipped', 'reason': 'kubectl not found'}
        try:
            version_result = _run(['kubectl', 'version', '--client', '-o', 'json'])
            detected_version = (json.loads(version_result.stdout)['clientVersion']['gitVersion']
                                if version_result.returncode == 0 else None)
            result = _run(['kubectl', 'create', 'configmap', 'x',
                           f'--from-env-file={path}', '--dry-run=client', '-o', 'json'])
            if result.returncode:
                return _error(_first_error(result), path, name, detected_version)
            return {'status': 'ok', 'version': detected_version,
                    'values': json.loads(result.stdout).get('data', {})}
        except (subprocess.TimeoutExpired, ValueError, OSError, KeyError) as exc:
            return _error(str(exc), path, name)
    raise ValueError(f'unknown parser: {name}')
