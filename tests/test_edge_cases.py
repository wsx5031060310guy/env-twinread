"""Boundary cases that should keep their original values across parsers."""

import json
import shutil
import subprocess
import sys

import pytest

from env_twinread.parsers import parse


def _cli(path, *args):
    return subprocess.run(
        [sys.executable, '-m', 'env_twinread.cli', str(path), *args],
        capture_output=True, text=True, timeout=35,
    )


def test_whitespace_only_file_has_zero_keys(tmp_path):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    env = tmp_path / 'blank.env'
    env.write_text(' \t\n\n')

    result = _cli(env, '--json', '--parsers', 'python-dotenv,node')

    assert result.returncode == 0
    report = json.loads(result.stdout)
    assert report['summary'] == {'keys': 0, 'differ': 0, 'exit_code': 0}
    assert report['keys'] == []
    assert {name: parser['keys'] for name, parser in report['parsers'].items()} == {
        'python-dotenv': 0, 'node': 0,
    }


@pytest.mark.parametrize('parser', ['python-dotenv', 'node'])
def test_long_unicode_and_timezone_values_survive_parsing(tmp_path, parser):
    if parser == 'node' and not shutil.which('node'):
        pytest.skip('node unavailable')
    env = tmp_path / 'values.env'
    long_value = 'x' * 8192 + '終'
    env.write_text(
        f'LONG={long_value}\nCAFE=咖啡☕\nSTAMP=2026-12-11T18:26:44+08:00\n',
        encoding='utf-8',
    )

    result = parse(parser, env)

    assert result['status'] == 'ok', result
    assert result['values'] == {
        'LONG': long_value,
        'CAFE': '咖啡☕',
        'STAMP': '2026-12-11T18:26:44+08:00',
    }


def test_fullwidth_key_reports_kubectl_error_without_losing_valid_keys(tmp_path):
    if not shutil.which('kubectl'):
        pytest.skip('kubectl unavailable')
    env = tmp_path / 'fullwidth.env'
    env.write_text('CAFE=咖啡☕\nＡ=全形\n', encoding='utf-8')

    result = _cli(env, '--json', '--parsers', 'python-dotenv,kubectl')

    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report['parsers']['python-dotenv']['keys'] == 2
    assert report['parsers']['kubectl']['error'] == 'invalid key name at line 2'
    assert report['summary'] == {'keys': 2, 'differ': 0, 'exit_code': 2}
    assert parse('python-dotenv', env)['values'] == {'CAFE': '咖啡☕', 'Ａ': '全形'}
    assert '咖啡☕' not in result.stdout
    assert '全形' not in result.stdout


def test_invalid_utf8_does_not_hide_valid_node_readings(tmp_path):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    env = tmp_path / 'invalid.env'
    env.write_bytes(b'A=ok\nB=\xff\n')

    result = _cli(env, '--json', '--parsers', 'python-dotenv,node')

    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report['parsers']['python-dotenv']['status'] == 'error'
    assert report['parsers']['node']['keys'] == 2
    assert report['summary'] == {'keys': 2, 'differ': 0, 'exit_code': 2}
    assert parse('node', env)['values'] == {'A': 'ok', 'B': '�'}


@pytest.mark.parametrize('names', ['', 'python-dotenv, node'])
def test_empty_or_space_padded_parser_name_is_invalid(tmp_path, names):
    env = tmp_path / 'input.env'
    env.write_text('A=1\n')

    result = _cli(env, '--parsers', names)

    assert result.returncode == 3
    assert ('--libs is empty' if not names else
            'unknown parser in --libs:  node (known: python-dotenv, node, dotenv, compose, kubectl)') in result.stderr
