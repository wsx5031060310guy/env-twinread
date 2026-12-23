"""Boundary cases: '#' inside quotes, several '=' in a value, and export lines.

All inputs are synthetic strings; no real .env file is read.
"""

import json
import shutil

import pytest

from env_twinread.compare import classify, compare, line_number
from env_twinread.parsers import parse

from test_review_fixes import run_cli


def _readings(**values):
    return {name.replace('_', '-'): {'status': 'ok', 'values': value}
            for name, value in values.items()}


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    ('a#b', '"a#b" # note', 'comment_kept'),
    ('a #b', "'a #b' # note", 'comment_kept'),
    ('a#b', '"a#b"#note', 'comment_kept'),
    ('a=#b=', '"a=#b=" # c=d', 'comment_kept'),
    ('', '"" # note', 'comment_kept'),
    # Without a trailing comment only the quotes differ.
    ('a #b', '"a #b"', 'quotes_kept'),
    # Not the same value, mismatched quotes, or text that is not a comment.
    ('a#b', '"a#c" # note', 'other'),
    ('a#b', '"a#b\' # note', 'other'),
    ('a#b', '"a#b" note', 'other'),
])
def test_quoted_hash_with_trailing_comment_kind(a, x, kind):
    assert classify(a, x) == kind


@pytest.mark.parametrize(('content', 'key', 'line'), [
    ('X=1\nURL:http://h/?a=1&b=2\n', 'URL', 2),
    ('X=1\nexport URL:http://h/?a=1&b=2\n', 'URL', 2),
    ('X=1\nTOKEN:"a=b=="\n', 'TOKEN', 2),
    # The raw key read by python-dotenv and Node keeps its line.
    ('X=1\nURL:http://h/?a=1&b=2\n', 'URL:http://h/?a', 2),
    # A continuation line is not a definition.
    ('NOTE="see\nURL=x"\nURL:b=c=d\n', 'URL', 3),
    # A plain assignment still wins.
    ('URL:b=c\nURL=a=b==\n', 'URL', 2),
    ('X=1\nTOKEN=a=b==\n', 'TOKEN', 2),
])
def test_value_with_several_equals_keeps_definition_line(content, key, line):
    assert line_number(content, key) == line


@pytest.mark.parametrize(('content', 'key', 'line'), [
    ("X=1\nexport 'KEY'=a=b\n", 'KEY', 2),
    ("X=1\n'KEY'=a#b\n", 'KEY', 2),
    ("X=1\nexport 'KEY'=a=b\n", "'KEY'", 2),
    # python-dotenv also accepts ':' inside a single-quoted key.
    ("X=1\nexport 'A:b'=c=d\n", 'A:b', 2),
    ("X=1\n'A:b'=c#d\n", 'A:b', 2),
    ('X=1\nexport\tKEY="a #b=c" # note\n', 'KEY', 2),
    ('X=1\nexport  KEY=a=b\n', 'KEY', 2),
    ('export NOTE="see #\nexport KEY=1"\nexport KEY=2\n', 'KEY', 3),
])
def test_export_line_keeps_definition_line(content, key, line):
    assert line_number(content, key) == line


@pytest.mark.parametrize('prefix', ['', 'export '])
@pytest.mark.parametrize('tail', ['', '  ', ' # note', '# note'])
def test_backslash_before_closing_quote_and_comment_keeps_later_lines(prefix, tail):
    content = f'{prefix}DIR="C:\\#x\\"{tail}\nB=x#y\nC="z"\nB=z#x\n'
    assert [line_number(content, key) for key in ('DIR', 'B', 'C')] == [1, 2, 3]


def test_colon_key_with_equals_is_reported_in_file_order():
    rows, total = compare(_readings(
        python_dotenv={'A:b': 'c=d', 'Z': '1#x'},
        node={'A:b': 'c=d', 'Z': '1'},
        compose={'A': 'b=c=d', 'Z': '1#x'},
    ), 'A:b=c=d\nZ=1#x\n')
    assert total == 3
    assert [(row['key'], row['line']) for row in rows] == [('A:b', 1), ('A', 1), ('Z', 2)]


@pytest.mark.parametrize('first', ['A:b=c', "'A'=c"])
def test_alias_of_another_parser_does_not_move_a_key_read_by_node(first):
    content = f'{first}\nNOTE="see\\" # note\nA=2#x\nend"\n'
    raw_key = first.split('=')[0]
    rows, _ = compare(_readings(
        python_dotenv={raw_key: 'c', 'NOTE': 'see" # note\nA=2#x\nend'},
        node={raw_key: 'c', 'NOTE': 'see\\', 'A': '2'},
    ), content)
    assert [(row['key'], row['line']) for row in rows] == [('NOTE', 2), ('A', 3)]


@pytest.mark.parametrize(('first', 'parser'), [
    ('A:b=c', 'compose'), ("'A'=c", 'python_dotenv'),
])
def test_alias_applies_when_its_parser_reads_the_key(first, parser):
    content = f'{first}\nNOTE="see\\" # note\nA=2#x\nend"\n'
    rows, _ = compare(_readings(**{parser: {'A': 'c'}, 'node': {'A': '2'}}), content)
    assert [(row['key'], row['line']) for row in rows] == [('A', 1)]


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_keeps_line_of_key_only_node_reads(tmp_path):
    path = tmp_path / 'synthetic.env'
    path.write_text('A:b=c\nNOTE="see\\" # note\nA=2#x\nend"\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    rows = json.loads(result.stdout)['keys']
    assert [(row['key'], row['line']) for row in rows] == [('NOTE', 2), ('A', 3)]


@pytest.mark.parametrize('parser', ['python-dotenv', 'node', 'compose'])
def test_parsers_return_untruncated_values(tmp_path, parser):
    path = tmp_path / 'synthetic.env'
    path.write_text('Q="a #b=c" # note\nE=a=b==\nexport X="p#q=r"\n')
    result = parse(parser, path)
    if result['status'] == 'skipped':
        pytest.skip(result['reason'])
    assert result['values'] == {'Q': 'a #b=c', 'E': 'a=b==', 'X': 'p#q=r'}


@pytest.mark.skipif(not shutil.which('kubectl'), reason='kubectl unavailable')
def test_cli_explains_quoted_hash_with_comment(tmp_path):
    path = tmp_path / 'synthetic.env'
    path.write_text('A="a#b" # note\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,kubectl')
    assert result.returncode == 1
    row, = json.loads(result.stdout)['keys']
    assert [group['kind'] for group in row['groups']] == [None, 'comment_kept']


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_locates_exported_quoted_key(tmp_path):
    path = tmp_path / 'synthetic.env'
    path.write_text("X=1\nexport 'KEY'=a=b\n")
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    rows = json.loads(result.stdout)['keys']
    assert {row['key']: row['line'] for row in rows} == {'KEY': 2, "'KEY'": 2}
