"""Regressions reproduced from the external review."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from env_twinread.compare import compare, line_number


def run_cli(path, *args, env=None):
    return subprocess.run(
        [sys.executable, '-m', 'env_twinread.cli', str(path), *args],
        capture_output=True, text=True, env=env, timeout=35,
    )


def test_unreadable_file_is_argument_error(tmp_path):
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        pytest.skip('root can read files with mode 000')
    path = tmp_path / 'unreadable.env'
    path.write_text('A=1\n')
    path.chmod(0)
    try:
        result = run_cli(path, '--parsers', 'python-dotenv,node')
    finally:
        path.chmod(0o600)
    assert result.returncode == 3
    assert f'cannot read {path}: Permission denied' in result.stderr
    assert 'Traceback' not in result.stderr


@pytest.mark.skipif(not shutil.which('kubectl'), reason='kubectl unavailable')
@pytest.mark.parametrize(('content', 'line'), [
    ('JSON="{\n  \\"a\\": 1\n}"\n', 2),
    ('  export A=1\n', 1),
    ('  A = x\n', 1),
    ('A=x\u2028y\nexport B=1\n', 2),
    ('A=x\x0cy\nexport B=1\n', 2),
    ('A="x\n' + 'y' * 400 + '"\n', 2),
])
def test_kubectl_error_reports_physical_line(tmp_path, content, line):
    path = tmp_path / 'invalid.env'
    path.write_text(content)
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,kubectl')
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report['parsers']['kubectl']['error'] == f'invalid key name at line {line}'
    assert 'y' * 100 not in result.stdout


@pytest.mark.skipif(not shutil.which('node') or
                    not (Path(__file__).parent / 'node_modules' / 'dotenv').exists(),
                    reason='node or npm dotenv unavailable')
def test_assignment_inside_multiline_value_is_not_key_definition(tmp_path):
    path = tmp_path / 'multiline.env'
    path.write_text('NOTE="see\nA=1 here"\nA=2#x\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert [(row['key'], row['line']) for row in report['keys']] == [('A', 3)]
    assert report['keys'][0]['groups'][1]['kind'] == 'cut_at_hash'


def test_escaped_quote_multiline_value_does_not_steal_definition_line():
    content = r'NOTE="see \"' + '\nA=1 here"\nA=2#x\n'
    assert line_number(content, 'A') == 3


def test_escaped_quote_multiline_assignment_on_earlier_line_is_not_definition():
    content = 'NOTE="see \\"\nA=inside\nend"\nA=${HOME}\n'
    assert line_number(content, 'A') == 4


@pytest.mark.skipif(not shutil.which('node') or
                    not (Path(__file__).parent / 'node_modules' / 'dotenv').exists(),
                    reason='node or npm dotenv unavailable')
def test_quote_mismatch_keeps_first_duplicate_definition(tmp_path):
    path = tmp_path / 'quote-duplicate.env'
    path.write_text('A="C:\\"\nB=x#y\nC="z"\nB=z#x\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report['parsers']['python-dotenv']['status'] == 'ok'
    assert report['parsers']['node']['status'] == 'ok'
    assert [(row['key'], row['line']) for row in report['keys']] == [('A', 1), ('B', 2), ('C', 3)]


@pytest.mark.skipif(not shutil.which('node') or
                    not (Path(__file__).parent / 'node_modules' / 'dotenv').exists(),
                    reason='node or npm dotenv unavailable')
@pytest.mark.parametrize('format_args', [('--json',), ()])
def test_non_utf8_stdout_still_emits_complete_report(tmp_path, format_args):
    path = tmp_path / 'unicode.env'
    path.write_text('名前=abc#1\n', encoding='utf-8')
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'cp1252'
    result = run_cli(path, '--parsers', 'python-dotenv,node', *format_args, env=env)
    assert result.returncode == 1
    assert 'Traceback' not in result.stderr
    if format_args:
        report = json.loads(result.stdout)
        assert report['keys'][0]['key'] == '名前'
        assert report['summary']['differ'] == 1
    else:
        assert '1 of 1 keys read differently.' in result.stdout
        assert 'line 1' in result.stdout


def test_many_keys_compare_in_near_linear_time():
    def measure(count):
        content = ''.join(f'K{i}=v{i}#x\n' for i in range(count))
        readings = {
            'python-dotenv': {'status': 'ok', 'values': {f'K{i}': f'v{i}#x' for i in range(count)}},
            'node': {'status': 'ok', 'values': {f'K{i}': f'v{i}' for i in range(count)}},
        }
        samples = []
        for _ in range(5):
            start = time.process_time()
            rows, total = compare(readings, content)
            samples.append(time.process_time() - start)
            assert total == count
            assert len(rows) == count
            assert rows[-1]['line'] == count
        return min(samples)

    small = measure(1000)
    large = measure(4000)
    assert large < small * 9
