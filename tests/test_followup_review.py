"""Reproductions for the follow-up review's remaining line-number defects."""

import json
from pathlib import Path
import shutil
import tempfile

import pytest

from test_review_fixes import run_cli


@pytest.mark.skipif(not shutil.which('kubectl'), reason='kubectl unavailable')
@pytest.mark.parametrize(('content', 'line'), [
    ('A=x\ry\nexport B=1\n', 2),
    ('A=1\nexport\vB=1\n', 2),
])
def test_kubectl_error_counts_only_lf_and_decodes_go_escapes(tmp_path, content, line):
    path = tmp_path / 'invalid.env'
    path.write_bytes(content.encode())
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,kubectl')
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report['parsers']['kubectl']['error'] == f'invalid key name at line {line}'


@pytest.mark.skipif(not all(shutil.which(name) for name in ('node', 'docker'))
                    or not (Path(__file__).parent / 'node_modules' / 'dotenv').exists(),
                    reason='node, npm dotenv, or docker unavailable')
def test_colon_delimited_multiline_value_does_not_steal_definition_line():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'colon-multiline.env'
        (Path(directory) / 'node_modules').symlink_to(Path(__file__).parent.resolve() / 'node_modules', target_is_directory=True)
        path.write_text('NOTE: "see\nA=1 here"\nA=2#x\n')
        result = run_cli(path, '--json', '--parsers', 'dotenv,compose')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert [(row['key'], row['line']) for row in report['keys']] == [('A', 3)]
    assert report['parsers']['dotenv']['keys'] == 2
    assert report['parsers']['compose']['keys'] == 2


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
@pytest.mark.parametrize(('content', 'parsers'), [
    ('PW="abc\nB=x#y\nC="ok"\n', 'node,kubectl'),
    ('A="C:\\dir\\"\nB=x#y\nC="z"\n', 'python-dotenv,node'),
])
def test_later_key_keeps_line_after_unclosed_or_single_quoted_value(tmp_path, content, parsers):
    path = tmp_path / 'quote.env'
    path.write_text(content)
    result = run_cli(path, '--json', '--parsers', parsers)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    lines = {row['key']: row['line'] for row in report['keys']}
    assert (lines['B'], lines['C']) == (2, 3)


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
@pytest.mark.parametrize(('content', 'expected'), [
    ('URL: http://h/p?a=b#c\n', [('URL: http://h/p?a', 1)]),
    ('A:B\nC=1#x\n', [('A:B', 1), ('C', 2)]),
    ('A: B=x#y\n', [('A: B', 1)]),
])
def test_colon_or_space_in_actual_key_keeps_definition_line(tmp_path, content, expected):
    path = tmp_path / 'unusual-key.env'
    path.write_text(content)
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert [(row['key'], row['line']) for row in report['keys']] == expected


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_lone_cr_still_locates_key_on_lf_line(tmp_path):
    path = tmp_path / 'lone-cr.env'
    path.write_bytes(b'A=1\rB=x#y\nC=1\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert next(row['line'] for row in report['keys'] if row['key'] == 'B') == 1


@pytest.mark.skipif(not shutil.which('kubectl'), reason='kubectl unavailable')
def test_other_parser_key_on_multiline_continuation_keeps_line(tmp_path):
    path = tmp_path / 'continuation.env'
    path.write_text('NOTE="see\nB=1 here"\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,kubectl')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert next(row['line'] for row in report['keys'] if row['key'] == 'B') == 2


@pytest.mark.skipif(not shutil.which('node') or
                    not (Path(__file__).parent / 'node_modules' / 'dotenv').exists(),
                    reason='node or npm dotenv unavailable')
def test_backtick_multiline_value_does_not_steal_definition_line(tmp_path):
    path = tmp_path / 'backtick.env'
    (tmp_path / 'node_modules').symlink_to(Path(__file__).parent.resolve() / 'node_modules', target_is_directory=True)
    path.write_text('NOTE=`see\nA=1 here`\nA="say \\"hi\\""\n')
    result = run_cli(path, '--json', '--parsers', 'node,dotenv')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert [(row['key'], row['line']) for row in report['keys']] == [('A', 3)]
