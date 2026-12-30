"""End-to-end CLI checks using only generated .env content."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def require_node_parser():
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node is unavailable')
    available = subprocess.run([node, '-p', 'typeof require("util").parseEnv'],
                               capture_output=True, text=True, timeout=10)
    if available.returncode or available.stdout.strip() != 'function':
        pytest.skip('Node util.parseEnv is unavailable')


@pytest.fixture
def isolated_dir():
    with tempfile.TemporaryDirectory(prefix='env-twinread-cli-test-') as directory:
        yield Path(directory)


def fixture_file(isolated_dir, size):
    path = isolated_dir / 'synthetic.env'
    lines = []
    differing = {}
    for index in range(size):
        key = f'KEY_{index:04d}'
        if index % 3 == 0:
            lines.append(f'{key}=prefix{index:04d}#suffix{index:04d}')
            differing[key] = index + 1
        elif index % 3 == 1:
            lines.append(f'{key}="quoted{index:04d}"')
        else:
            lines.append(f'{key}=plain_{index:04d}')
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return path, differing


def cli(isolated_dir, *args):
    executable = shutil.which('env-twinread')
    assert executable, 'install the project CLI before running end-to-end tests'
    env = {'PATH': os.environ['PATH'], 'HOME': str(isolated_dir),
           'XDG_CACHE_HOME': str(isolated_dir / 'cache')}
    return subprocess.run([executable, *map(str, args)], cwd=isolated_dir, env=env,
                          capture_output=True, text=True, timeout=45)


def test_large_cli_json_is_complete_and_repeatable(isolated_dir):
    path, differing = fixture_file(isolated_dir, 2400)
    args = (path, '--parsers', 'python-dotenv,node', '--json')
    first = cli(isolated_dir, *args)
    second = cli(isolated_dir, *args)
    assert (first.returncode, second.returncode) == (1, 1)
    assert first.stdout == second.stdout
    assert first.stderr == second.stderr == ''
    assert len(first.stdout.splitlines()) == 1
    report = json.loads(first.stdout)
    assert report['summary'] == {'keys': 2400, 'differ': len(differing), 'exit_code': 1}
    assert list(report['parsers']) == ['python-dotenv', 'node']
    assert [library['name'] for library in report['libraries']] == ['python-dotenv', 'node']
    assert all(parser['status'] == 'ok' and parser['keys'] == 2400
               for parser in report['parsers'].values())
    assert {row['key']: row['line'] for row in report['keys']} == differing
    for row in report['keys']:
        assert [group['parsers'] for group in row['groups']] == [['python-dotenv'], ['node']]
        assert [group['libraries'] for group in row['groups']] == [['python-dotenv'], ['node']]
        assert [group['kind'] for group in row['groups']] == [None, 'cut_at_hash']
        assert all('value' not in group for group in row['groups'])
    assert 'suffix0000' not in first.stdout


def test_large_cli_text_matches_json_rows(isolated_dir):
    path, differing = fixture_file(isolated_dir, 900)
    text = cli(isolated_dir, path, '--libs', 'python-dotenv,node')
    machine = cli(isolated_dir, path, '--libs', 'python-dotenv,node', '--json')
    assert (text.returncode, machine.returncode) == (1, 1)
    report = json.loads(machine.stdout)
    assert report['summary'] == {'keys': 900, 'differ': len(differing), 'exit_code': 1}
    headings = re.findall(r'^(KEY_\d{4})  \(line (\d+)\)  2 different readings$',
                          text.stdout, re.MULTILINE)
    assert {key: int(line) for key, line in headings} == differing
    assert len(headings) == len(report['keys'])
    assert f'{len(differing)} of 900 keys read differently.' in text.stdout
    assert text.stdout.count("value stops at '#'") == len(differing)
    assert 'suffix0000' not in text.stdout


def test_large_cli_equal_and_single_parser_exit_codes(isolated_dir):
    path = isolated_dir / 'equal.env'
    path.write_text(''.join(f'EQUAL_{index:04d}=plain_{index:04d}\n'
                            for index in range(1500)), encoding='utf-8')
    for format_args in ((), ('--json',)):
        equal = cli(isolated_dir, path, '--parsers', 'python-dotenv,node', *format_args)
        single = cli(isolated_dir, path, '--parsers', 'python-dotenv', *format_args)
        assert (equal.returncode, single.returncode) == (0, 2)
        if format_args:
            assert json.loads(equal.stdout)['summary'] == {'keys': 1500, 'differ': 0, 'exit_code': 0}
            assert json.loads(single.stdout)['summary'] == {'keys': 1500, 'differ': 0, 'exit_code': 2}
        else:
            assert 'All 1500 keys read the same.' in equal.stdout
            assert 'nothing was compared.' in single.stdout


@pytest.mark.parametrize('args,expected', [
    (('--unknown',), 'unrecognized arguments'),
    (('--parsers', 'python-dotenv,INVALID'), 'unknown parser in --libs'),
    (('--parsers', 'python-dotenv,'), '--libs is empty'),
])
def test_large_cli_bad_options_exit_three(isolated_dir, args, expected):
    path, _ = fixture_file(isolated_dir, 600)
    result = cli(isolated_dir, path, *args)
    assert result.returncode == 3
    assert result.stdout == ''
    assert expected in result.stderr


@pytest.mark.parametrize('kind', ['missing', 'directory'])
def test_large_cli_invalid_file_exit_three(isolated_dir, kind):
    path = isolated_dir / 'missing.env' if kind == 'missing' else isolated_dir
    result = cli(isolated_dir, path, '--json')
    assert result.returncode == 3
    assert result.stdout == ''
    assert f'cannot read {path}:' in result.stderr
