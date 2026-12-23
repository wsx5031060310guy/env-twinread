"""Duplicate keys, '\\n' escapes, and quoted values that span lines.

All inputs are synthetic strings; no real .env file is read.
"""

import json
import shutil

import pytest

from env_twinread.compare import classify, compare, line_number

from test_review_fixes import run_cli


def _readings(**values):
    return {name.replace('_', '-'): {'status': 'ok', 'values': value}
            for name, value in values.items()}


def _rows(path, content, parsers):
    path.write_text(content)
    result = run_cli(path, '--json', '--parsers', parsers)
    report = json.loads(result.stdout)
    for name in parsers.split(','):
        if report['parsers'][name]['status'] == 'skipped':
            pytest.skip(f'{name} unavailable')
        assert report['parsers'][name]['status'] == 'ok', report
    return {row['key']: (row['line'], [group['kind'] for group in row['groups']])
            for row in report['keys']}


# Duplicate keys: a line that none of the compared parsers can read is not a definition.

@pytest.mark.parametrize(('content', 'values', 'line'), [
    # Only npm dotenv and compose read 'A: 1'.
    ('A: 1\nA=2#x\n', {'python_dotenv': '2#x', 'node': '2'}, 2),
    ('A: 1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 1),
    ('A: 1\nA=2#x\n', {'node': '2', 'compose': '2#x'}, 1),
    ('export A: 1\nX=1\nA=2#x\n', {'python_dotenv': '2#x', 'node': '2'}, 3),
    # npm dotenv needs the ':' right after the key and whitespace after it; compose does not.
    ('A:1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 2),
    ('A :1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 2),
    ('A : 1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 2),
    ('A\t: 1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 2),
    ('export A:1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 2),
    ('A:1\nA=2#x\n', {'node': '2', 'compose': '2#x'}, 1),
    ('A : 1\nA=2#x\n', {'dotenv': '2', 'compose': '2#x'}, 1),
    ('A:\t1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 1),
    ('A:\nX=1\nA=2#x\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 1),
    ('A:\r\nX=1\r\nA=2#x\r\n', {'python_dotenv': '2#x', 'dotenv': '2'}, 1),
    # Only python-dotenv and kubectl read a key without a separator.
    ('A\nA=2#x\n', {'node': '2', 'compose': '2#x'}, 2),
    ('A\nA=2#x\n', {'python_dotenv': '2#x', 'node': '2'}, 1),
    ('A\nA=2#x\n', {'node': '2', 'kubectl': '2#x'}, 1),
    # The first readable definition is still the one reported.
    ('A=1\nA: 3\nA\nA=2#x\n', {'python_dotenv': '2#x', 'node': '2'}, 1),
])
def test_duplicate_key_line_is_one_a_compared_parser_reads(content, values, line):
    rows, _ = compare(_readings(**{name: {'A': value} for name, value in values.items()}), content)
    assert [(row['key'], row['line']) for row in rows] == [('A', line)]


@pytest.mark.parametrize('content', ['A: 1\nA=2\n', 'A\nA=2\n'])
def test_line_number_without_parsers_keeps_first_definition(content):
    assert line_number(content, 'A') == 1


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_duplicate_key_skips_line_neither_parser_reads(tmp_path):
    rows = _rows(tmp_path / 'synthetic.env', 'A: 1\nB=x\nA=2#x\n', 'python-dotenv,node')
    assert rows == {'A': (3, [None, 'cut_at_hash'])}


# Escapes: decoding '\n' is a backslash difference, not an unrelated value.

@pytest.mark.parametrize(('a', 'x', 'kind'), [
    ('a\nb', 'a\\nb', 'backslashes'),
    ('a\\nb', 'a\nb', 'backslashes'),
    ('a\tb', 'a\\tb', 'backslashes'),
    ('a\r\nb', 'a\\r\nb', 'backslashes'),
    # "a\\nb": one parser reads backslash + n, the other backslash + newline.
    ('a\\nb', 'a\\\nb', 'backslashes'),
    ('a\nb', '"a\\nb" # note', 'comment_kept'),
    ('a\n"b" #c', '"a\\n\\"b\\" #c"#note', 'comment_kept'),
    ('a\nb', '"a\\nc" # note', 'other'),
    ('a\nb', '"a\\nb" note', 'other'),
    ('a\nb', "'a\\nb' # note", 'other'),
    ('a\nb', 'anb', 'other'),
])
def test_newline_escape_kind(a, x, kind):
    assert classify(a, x) == kind


def test_cli_explains_newline_escape_with_comment(tmp_path):
    rows = _rows(tmp_path / 'synthetic.env', 'A="a\\nb" # note\n', 'python-dotenv,kubectl')
    assert rows == {'A': (1, [None, 'comment_kept'])}


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_explains_escape_only_one_parser_decodes(tmp_path):
    rows = _rows(tmp_path / 'synthetic.env', 'A="a\\nb\\tc"\n', 'python-dotenv,node')
    assert rows == {'A': (1, [None, 'backslashes'])}


# Quoted values spanning lines: a parser that stops at the first line expanded nothing.

@pytest.mark.parametrize(('full', 'first'), [
    ('x\nB=$HOME\nD=z', '"x'),
    ('x\nB=$HOME\nD=z', "'x"),
    ('x\nB=$HOME\nD=z', '`x'),
    ('x\r\nB=$HOME\r\nD=z', '"x'),
    ('x "y" z\nB=$HOME\nD=z', '"x \\"y\\" z'),
    ('x\ny\nB=$HOME', '"x\\ny'),
])
def test_value_cut_at_first_line_is_not_variable_expansion(full, first):
    assert classify(full, first) == 'other'
    assert classify(first, full) == 'other'


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    ('x\nB=$HOME', 'x\nB=/root', 'expanded'),
    ('x\nB=/root', 'x\nB=$HOME', 'not_expanded'),
    ('/root\nB=1', '"$HOME', 'not_expanded'),
])
def test_multiline_variable_expansion_is_still_reported(a, x, kind):
    assert classify(a, x) == kind


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_multiline_value_cut_by_kubectl_is_not_expansion(tmp_path):
    rows = _rows(tmp_path / 'synthetic.env', 'A="x\nB=$HOME\nD=z"\nE=1#2\n', 'node,kubectl')
    assert rows == {'A': (1, [None, 'other']), 'B': (2, [None, 'extra']),
                    'D': (3, [None, 'extra']), 'E': (4, [None, 'comment_kept'])}
