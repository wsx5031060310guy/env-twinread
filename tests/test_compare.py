import pytest

from env_twinread.compare import classify, compare, line_number, UNDEFINED


@pytest.mark.parametrize(('a', 'x', 'want', 'miss'), [
    ('a', UNDEFINED, 'absent', 'b'),
    (UNDEFINED, 'a', 'extra', UNDEFINED),
    ('a', None, 'no_value', 'b'),
    (None, 'a', 'has_value', None),
    ('a', '"a"', 'quotes_kept', 'b'),
    ('a', "'a'", 'quotes_kept', "'a"),
    ('abc#tail', 'abc', 'cut_at_hash', 'ab'),
    ('abc', 'abc #tail', 'comment_kept', 'ab #tail'),
    ('abc', ' abc ', 'whitespace', 'ab'),
    ('abc', '${X}', 'not_expanded', 'xyz'),
    ('${X}', 'abc', 'expanded', '$xyz'),
    ('a$b', 'a$$b', 'dollar_escape', 'a$$$b'),
    ('`a`', 'a', 'backticks', 'b'),
    ('a\\b', 'ab', 'backslashes', 'b'),
])
def test_classification_rule_and_nonmatch(a, x, want, miss):
    assert classify(a, x) == want
    assert classify(a, miss) != want


def test_other_and_equal():
    assert classify('one', 'two') == 'other'
    assert classify('same', 'same') is None
    assert classify('same', 'same') != 'other'
    assert classify("'a'", '"a"') != 'quotes_kept'


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    ('', "''", 'quotes_kept'),
    ('abc #comment', 'abc', 'cut_at_hash'),
    ('a$$b', 'a$b', 'dollar_escape'),
    ('tick', '`tick`', 'backticks'),
])
def test_classify_short_quotes_and_reverse_transformations(a, x, kind):
    assert classify(a, x) == kind


@pytest.mark.parametrize(('content', 'key', 'line'), [
    ('AXB=wrong\nA.B=right\n', 'A.B', 2),
    ('A:1\n', 'A', 1),
])
def test_line_number_matches_literal_key_and_colon_separator(content, key, line):
    assert line_number(content, key) == line


def test_group_order_line_and_key_order():
    readings = {
        'python-dotenv': {'status': 'ok', 'values': {'LATE': 'a', 'FIRST': 'a', 'MISSING': 'a'}},
        'node': {'status': 'ok', 'values': {'FIRST': 'b', 'LATE': 'b'}},
        'dotenv': {'status': 'ok', 'values': {'FIRST': 'b', 'LATE': 'b'}},
        'compose': {'status': 'ok', 'values': {'FIRST': 'a', 'LATE': 'a'}},
    }
    rows, total = compare(readings, 'export FIRST=1\nLATE=2\n')
    assert total == 3
    assert [r['key'] for r in rows] == ['FIRST', 'LATE', 'MISSING']
    assert [r['line'] for r in rows] == [1, 2, None]
    assert rows[0]['groups'] == [
        {'label': 'A', 'parsers': ['python-dotenv', 'compose'], 'kind': None, 'value': 'a'},
        {'label': 'B', 'parsers': ['node', 'dotenv'], 'kind': 'other', 'value': 'b'},
    ]
    assert rows[2]['groups'][1]['kind'] == 'extra'


def test_bom_key_and_first_line():
    readings = {'python-dotenv': {'status': 'ok', 'values': {'A': 'x'}},
                'node': {'status': 'ok', 'values': {'\ufeffA': 'x'}}}
    rows, total = compare(readings, '\ufeffA=x\n')
    assert total == 2
    assert [(r['key'], r['line']) for r in rows] == [('A', 1), ('\ufeffA', 1)]
