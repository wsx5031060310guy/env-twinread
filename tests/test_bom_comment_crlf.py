"""Boundary cases: a leading BOM, comments after unquoted text, and CRLF line endings.

All inputs are synthetic strings; no real .env file is read.
"""

import json
import shutil

import pytest

from env_twinread.compare import classify, compare, line_number

from test_review_fixes import run_cli


def _report(tmp_path, content, parsers):
    path = tmp_path / 'synthetic.env'
    path.write_bytes(content.encode())
    result = run_cli(path, '--json', '--parsers', parsers)
    report = json.loads(result.stdout)
    for name, parser in report['parsers'].items():
        if parser['status'] == 'skipped':
            pytest.skip(f'{name}: {parser["reason"]}')
    return report


@pytest.mark.parametrize(('content', 'key', 'line'), [
    ('﻿  A=1\nB=2\n', '﻿  A', 1),
    ('﻿\tA=1 # note\r\nB=2\r\n', '﻿\tA', 1),
    ('﻿  export A=1\n', '﻿  export A', 1),
    # A BOM left in the middle by joining two files belongs to that line's key.
    ('X=1\n﻿A=2\n', '﻿A', 2),
])
def test_key_with_bom_keeps_its_line(content, key, line):
    assert line_number(content, key) == line


def test_indented_bom_key_is_reported_in_file_order():
    rows, _ = compare({
        'python-dotenv': {'status': 'ok', 'values': {'A': '1', 'B': 'x#y'}},
        'node': {'status': 'ok', 'values': {'﻿  A': '1', 'B': 'x'}},
    }, '﻿  A=1\nB=x#y\n')
    assert [(row['key'], row['line']) for row in rows] == [('A', 1), ('﻿  A', 1), ('B', 2)]


@pytest.mark.parametrize(('content', 'key', 'line'), [
    ('X=1\nKEY # note\n', 'KEY', 2),
    ('X=1\r\nKEY # note\r\n', 'KEY', 2),
    ('X=1\nKEY#note\n', 'KEY', 2),
    ('X=1\nexport KEY # a=b\n', 'KEY', 2),
    ("X=1\n'KEY' # note\nKEY=1\n", 'KEY', 2),
    ('X=1\nKEY: # note\n', 'KEY:', 2),
])
def test_bare_key_with_comment_keeps_its_line(content, key, line):
    rows, _ = compare({
        'python-dotenv': {'status': 'ok', 'values': {key: None}},
        'node': {'status': 'ok', 'values': {}},
    }, content)
    assert [(row['key'], row['line']) for row in rows] == [(key, line)]


@pytest.mark.parametrize(('content', 'line'), [
    # After the export prefix only a comment is left, so line 1 defines nothing.
    ('export # note\nexport=x#y\n', 2),
    ('  export\t# a=b\nexport=x#y\n', 2),
    # Here 'export' is the key itself.
    ('export# note\nexport=x#y\n', 1),
    ('export export # note\nexport=x#y\n', 1),
])
def test_export_prefix_before_comment_is_not_a_key(content, line):
    rows, _ = compare({
        'python-dotenv': {'status': 'ok', 'values': {'export': 'x#y'}},
        'node': {'status': 'ok', 'values': {'export': 'x'}},
    }, content)
    assert [(row['key'], row['line']) for row in rows] == [('export', line)]


@pytest.mark.parametrize(('a', 'x'), [
    ('l1\nl2', 'l1\r\nl2'), ('l1\r\nl2', 'l1\nl2'), ('l1\n\n$HOME', 'l1\r\n\r\n$HOME'),
])
def test_crlf_kept_inside_value_has_its_own_kind(a, x):
    assert classify(a, x) == 'line_endings'


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_locates_indented_key_after_bom(tmp_path):
    report = _report(tmp_path, '﻿  A=1\r\nB=x#y\r\n', 'python-dotenv,node')
    assert [(row['key'], row['line']) for row in report['keys']] == [
        ('A', 1), ('﻿  A', 1), ('B', 2)]


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_locates_bare_key_with_comment(tmp_path):
    report = _report(tmp_path, 'A=val # note\nKEY # note\n', 'python-dotenv,node')
    assert [(row['key'], row['line']) for row in report['keys']] == [('KEY', 2)]


@pytest.mark.skipif(not shutil.which('docker'), reason='docker unavailable')
def test_cli_explains_crlf_kept_in_multiline_value(tmp_path):
    report = _report(tmp_path, 'A="l1\r\nl2" # note\r\nB=2\r\n', 'python-dotenv,compose')
    row, = report['keys']
    assert [(group['kind'], group['kind_text']) for group in row['groups']] == [
        (None, None), ('line_endings', 'CRLF and LF line endings differ')]
