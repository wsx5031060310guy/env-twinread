"""Bounded CLI fuzz checks for this tool's own reporting contract."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest


ROOT = Path(__file__).resolve().parents[1]
FUZZ = settings(max_examples=25, deadline=None,
                suppress_health_check=[HealthCheck.too_slow,
                                       HealthCheck.function_scoped_fixture])
TEXT = st.text(max_size=160)


def run_cli(path, *options):
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    return subprocess.run(
        [sys.executable, '-m', 'env_twinread.cli', str(path), *options],
        env=env, capture_output=True, timeout=5,
    )


def report_for(result):
    assert result.returncode in {0, 1, 2, 3}, result.stderr
    assert result.stdout, result.stderr
    report = json.loads(result.stdout.decode('utf-8'))
    assert set(report) == {'tool', 'version', 'file', 'parsers', 'libraries', 'keys', 'summary'}
    assert report['tool'] == 'env-twinread'
    assert set(report['summary']) == {'keys', 'differ', 'exit_code'}
    assert report['summary']['exit_code'] == result.returncode
    assert report['summary']['differ'] == len(report['keys'])
    assert isinstance(report['summary']['keys'], int)
    for parser in report['parsers'].values():
        assert parser['status'] in {'ok', 'error', 'skipped'}
        assert {'ok': 'keys', 'error': 'error', 'skipped': 'reason'}[parser['status']] in parser
    for row in report['keys']:
        assert set(row) == {'key', 'line', 'groups'}
        assert all(set(group) == {'label', 'parsers', 'libraries', 'kind', 'kind_text'}
                   and group['libraries'] == group['parsers'] for group in row['groups'])
    return report


@FUZZ
@given(TEXT, st.sampled_from(['', '\n', '\r', '\x00', '\t']),
       st.sampled_from([0, 1, 8192]))
def test_arbitrary_unicode_control_and_long_values_keep_valid_json(tmp_path, value, control, padding):
    path = tmp_path / 'random.env'
    path.write_bytes(('A=' + value + control + 'z' * padding).encode('utf-8'))
    result = run_cli(path, '--json', '--parsers', 'python-dotenv')
    report = report_for(result)
    assert report['file'] == str(path)
    assert list(report['parsers']) == ['python-dotenv']
    assert result.returncode == 2


@FUZZ
@given(TEXT, st.sampled_from(['\n', '\r', '\x00', '\t']),
       st.sampled_from([0, 8192]))
def test_arbitrary_text_input_keeps_readable_cli_output(tmp_path, value, control, padding):
    path = tmp_path / 'text.env'
    path.write_bytes(('A=' + value + control + 'z' * padding).encode('utf-8'))
    result = run_cli(path, '--parsers', 'python-dotenv', '--show-values')
    output = result.stdout.decode('utf-8')
    assert result.returncode == 2, result.stderr
    assert output.startswith('env-twinread ')
    assert 'Fewer than 2 parsers could read the file' in output


@FUZZ
@given(st.sampled_from([b'\n', b'\r\n', b'\r']),
       st.sampled_from([b'', b'\xef\xbb\xbf']),
       st.sampled_from([b'', b'\x00', b'\xff']))
def test_file_newlines_bom_invalid_utf8_and_nul_keep_report(tmp_path, newline, bom, suffix):
    path = tmp_path / 'lines.env'
    path.write_bytes(bom + newline.join([b'A=one', b'B=two', b'C=three' + suffix]) + newline)
    result = run_cli(path, '--json', '--parsers', 'python-dotenv')
    report = report_for(result)
    assert report['file'] == str(path)
    if suffix == b'\xff':
        assert report['parsers']['python-dotenv']['status'] == 'error'
        assert report['summary']['keys'] == 0
    else:
        assert report['parsers']['python-dotenv']['status'] == 'ok'
        assert report['parsers']['python-dotenv']['keys'] == 3
        assert report['summary']['keys'] == 3


@FUZZ
@given(st.sampled_from([b'\n', b'\r\n', b'\r']),
       st.sampled_from([b'', b'\xef\xbb\xbf']),
       st.sampled_from([b'', b'\x00', b'\xff']))
def test_node_file_boundaries_keep_complete_json(tmp_path, newline, bom, suffix):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    path = tmp_path / 'node.env'
    path.write_bytes(bom + newline.join([b'A=one', b'B=two', b'C=three' + suffix]) + newline)
    result = run_cli(path, '--json', '--parsers', 'node')
    report = report_for(result)
    assert report['file'] == str(path)
    if report['parsers']['node']['status'] == 'skipped':
        pytest.skip('Node util.parseEnv unavailable')
    assert report['parsers']['node']['status'] in {'ok', 'error'}
    if report['parsers']['node']['status'] == 'ok':
        assert report['parsers']['node']['keys'] >= 1


@FUZZ
@given(TEXT.filter(lambda name: '\x00' not in name))
def test_invalid_parser_names_return_documented_argument_error(tmp_path, name):
    path = tmp_path / 'valid.env'
    path.write_bytes(b'A=one\n')
    result = run_cli(path, '--parsers', name + ',definitely-invalid')
    assert result.returncode == 3, result.stderr
    assert b'env-twinread: error:' in result.stderr


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cr_only_file_reports_physical_line_numbers(tmp_path):
    path = tmp_path / 'cr-only.env'
    path.write_bytes(b'A=one\rB=two#hash\rC=three\r')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    report = report_for(result)
    if report['parsers']['node']['status'] == 'skipped':
        pytest.skip('Node util.parseEnv unavailable')
    assert report['summary'] == {'keys': 3, 'differ': 3, 'exit_code': 1}
    assert [(row['key'], row['line']) for row in report['keys']] == [
        ('A', 1), ('B', 2), ('C', 3),
    ]
