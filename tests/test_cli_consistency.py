"""User-facing compatibility checks for the twinread CLI family."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


FIXTURES = Path(__file__).parent / 'fixtures'


def run(*args, env=None):
    return subprocess.run([sys.executable, '-m', 'env_twinread.cli', *map(str, args)],
                          capture_output=True, text=True, env=env, timeout=35)


def test_version_works_without_file():
    result = run('--version')
    assert (result.returncode, result.stdout, result.stderr) == (0, 'env-twinread 0.2.1\n', '')


def test_libs_alias_keeps_parsers_and_validates_values():
    for flag in ('--libs', '--parsers'):
        result = run(FIXTURES / 'hash.env', flag, 'python-dotenv', '--json')
        assert result.returncode == 2
        assert list(json.loads(result.stdout)['parsers']) == ['python-dotenv']
    for value, expected in [('', '--libs is empty'),
                            ('node,UNKNOWN', 'unknown parser in --libs: UNKNOWN'),
                            ('node,', '--libs is empty')]:
        result = run(FIXTURES / 'hash.env', '--libs', value)
        assert result.returncode == 3
        assert expected in result.stderr
        if 'unknown' in expected:
            assert 'known: python-dotenv, node, dotenv, compose, kubectl' in result.stderr
        assert result.stdout == ''


def test_help_explains_options_and_parser_names():
    result = run('--help')
    assert result.returncode == 0
    for text in ('Compare how', 'PATH', '--libs LIST', '--parsers LIST', '--install-js',
                 '--version', 'python-dotenv', 'node', 'dotenv', 'compose', 'kubectl'):
        assert text in result.stdout


def test_help_explains_all_exit_codes():
    result = run('--help')
    assert result.returncode == 0
    help_text = ' '.join(result.stdout.split())
    for meaning in ('0 At least two parsers ran and read every key the same way',
                    '1 Some keys differ, or a parser could not read the file at all',
                    '2 Fewer than two parsers could run, so nothing was compared',
                    '3 File not found, unreadable, bad arguments, missing required Python dependency, or --install-js failure'):
        assert meaning in help_text


def test_json_libraries_and_groups_keep_old_fields():
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    result = run(FIXTURES / 'hash.env', '--libs', 'python-dotenv,node', '--json')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert [item['name'] for item in report['libraries']] == ['python-dotenv', 'node']
    assert all(set(('name', 'status', 'version', 'reason')) <= item.keys()
               for item in report['libraries'])
    assert report['libraries'][0]['status'] == 'ok'
    assert report['libraries'][0]['reason'] is None
    assert report['libraries'][0]['keys'] == 1
    assert report['parsers']['python-dotenv']['keys'] == 1
    group = report['keys'][0]['groups'][1]
    assert group['parsers'] == group['libraries'] == ['node']
    assert group['kind'] == 'cut_at_hash'
    assert group['kind_text'] == "value stops at '#'"
    assert report['keys'][0]['groups'][0]['kind_text'] is None


def test_unknown_option_prints_usage_but_invalid_value_does_not():
    unknown = run(FIXTURES / 'hash.env', '--bogus')
    assert unknown.returncode == 3
    assert unknown.stderr.startswith('usage: env-twinread')
    invalid = run(FIXTURES / 'hash.env', '--libs', 'nope')
    assert invalid.returncode == 3
    assert invalid.stderr.startswith('env-twinread: error:')
    assert 'usage:' not in invalid.stderr


def test_missing_file_explains_cause():
    path = FIXTURES / 'missing.env'
    result = run(path)
    assert result.returncode == 3
    assert f'cannot read {path}:' in result.stderr
    assert 'No such file or directory' in result.stderr


def test_missing_python_dependency_is_cli_error(tmp_path):
    (tmp_path / 'dotenv.py').write_text('raise ImportError("missing test dependency")\n')
    env = os.environ.copy()
    env['PYTHONPATH'] = str(tmp_path) + os.pathsep + str(Path(__file__).parents[1] / 'src')
    result = run(FIXTURES / 'hash.env', env=env)
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'env-twinread: error: python-dotenv is not installed' in result.stderr
    assert 'Traceback' not in result.stderr


def test_missing_npm_hint_mentions_install_js(tmp_path):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    path = tmp_path / 'example.env'
    path.write_text('A=one\n')
    env = os.environ.copy()
    env['XDG_CACHE_HOME'] = str(tmp_path / 'cache')
    result = run(path, '--libs', 'python-dotenv,dotenv', '--json', env=env)
    assert result.returncode == 2
    reason = json.loads(result.stdout)['parsers']['dotenv']['reason']
    assert 'run env-twinread --install-js' in reason


def test_install_js_failure_reports_error_without_success(tmp_path):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'node').symlink_to(shutil.which('node'))
    env = os.environ.copy()
    env['PATH'] = str(bin_dir)
    env['XDG_CACHE_HOME'] = str(tmp_path / 'cache')
    result = run('--install-js', env=env)
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'env-twinread: error: --install-js failed: npm not found' in result.stderr


def test_install_js_checks_package_after_npm_reports_success(tmp_path):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    npm = bin_dir / 'npm'
    npm.write_text('#!/bin/sh\nexit 0\n')
    npm.chmod(0o755)
    env = os.environ.copy()
    env['PATH'] = str(bin_dir)
    env['XDG_CACHE_HOME'] = str(tmp_path / 'cache')
    result = run('--install-js', env=env)
    assert result.returncode == 3
    assert result.stdout == ''
    assert 'env-twinread: error: --install-js failed:' in result.stderr


def test_install_js_uses_cache_and_can_compare(tmp_path):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'node').symlink_to(shutil.which('node'))
    npm = bin_dir / 'npm'
    npm.write_text('#!/bin/sh\n/bin/mkdir -p node_modules/dotenv/lib\n'
                   'printf \'{"name":"dotenv","version":"18.0.10","main":"lib/main.js"}\' > node_modules/dotenv/package.json\n'
                   'printf \'exports.parse = function () { return {A: "different"}; };\' > node_modules/dotenv/lib/main.js\n')
    npm.chmod(0o755)
    path = tmp_path / 'example.env'
    path.write_text('A=same\n')
    env = os.environ.copy()
    env['PATH'] = str(bin_dir)
    env['XDG_CACHE_HOME'] = str(tmp_path / 'cache')
    result = run(path, '--libs', 'python-dotenv,dotenv', '--install-js', '--json', env=env)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report['parsers']['dotenv']['status'] == 'ok'
    assert report['keys'][0]['key'] == 'A'
    assert report['summary'] == {'keys': 1, 'differ': 1, 'exit_code': 1}
