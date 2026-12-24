r"""Literal '\n' in single quotes, comments after unquoted values, and empty values.

All inputs are synthetic strings; no real .env file is read.
"""

import json
import shutil

import pytest

from env_twinread.compare import classify
from env_twinread.parsers import parse

from test_review_fixes import run_cli


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    # Single quotes keep '\n' as two characters; only \\ and \' are escapes there.
    ('a\\nb', "'a\\nb' # note", 'comment_kept'),
    ('a\\nb', "'a\\\\nb' # note", 'comment_kept'),
    ("it's\\n", "'it\\'s\\n' # costs $5", 'comment_kept'),
    ('a\\nb', " 'a\\nb'", 'quotes_kept'),
    ('a\\nb', " 'a\\nb' # note", 'comment_kept'),
    ('a\nb', "'a\\nb' # note", 'other'),
    ('a\nb', " 'a\\nb' # note", 'other'),
    ("it's", "'it\\'s' note", 'other'),
    # Whitespace before an unquoted value does not hide the comment.
    ('a', ' a # note', 'comment_kept'),
    ('a', '\ta#note', 'comment_kept'),
    ('a', ' a # costs $5', 'comment_kept'),
    ('a', ' b # note', 'other'),
    ('a', ' a note', 'other'),
    # Empty values.
    ('', '"" ', 'quotes_kept'),
    ('', " ''", 'quotes_kept'),
    ('', ' "" # note', 'comment_kept'),
    ('', ' # note', 'comment_kept'),
    ('', '  ', 'whitespace'),
    ('', ' "', 'other'),
    # Both values have the quotes, so only the whitespace differs.
    ('"a"', ' "a"', 'whitespace'),
])
def test_kind(a, x, kind):
    assert classify(a, x) == kind


CASES = [
    # content after KEY=, value the .env parsers agree on, kind of the kubectl reading
    ("'a\\nb'", 'a\\nb', 'quotes_kept'),
    ("'a\\nb' # note", 'a\\nb', 'comment_kept'),
    (" 'a\\nb'", 'a\\nb', 'quotes_kept'),
    ('a # note', 'a', 'comment_kept'),
    (' a # costs $5', 'a', 'comment_kept'),
    ('', '', None),
    ('""', '', 'quotes_kept'),
    ('"" ', '', 'quotes_kept'),
    (' ""', '', 'quotes_kept'),
    (' "" # note', '', 'comment_kept'),
]


@pytest.mark.parametrize('parser', ['python-dotenv', 'node', 'dotenv', 'compose'])
@pytest.mark.parametrize(('text', 'value'), [case[:2] for case in CASES])
def test_parsers_agree_on_value(tmp_path, monkeypatch, parser, text, value):
    # npm dotenv is resolved from the working directory.
    monkeypatch.chdir(__file__.rsplit('test_', 1)[0])
    path = tmp_path / 'synthetic.env'
    path.write_text(f'KEY={text}\nB=1\n')
    result = parse(parser, path)
    if result['status'] == 'skipped':
        pytest.skip(result['reason'])
    assert result['status'] == 'ok', result
    assert result['values'] == {'KEY': value, 'B': '1'}


@pytest.mark.skipif(not shutil.which('kubectl'), reason='kubectl unavailable')
@pytest.mark.parametrize(('text', 'kind'), [(case[0], case[2]) for case in CASES])
def test_cli_explains_kubectl_reading(tmp_path, text, kind):
    path = tmp_path / 'synthetic.env'
    path.write_text(f'X=1\nKEY={text}\nB=1\n')
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,kubectl')
    assert result.returncode == (0 if kind is None else 1), result.stderr
    rows = [(row['key'], row['line'], [group['kind'] for group in row['groups']])
            for row in json.loads(result.stdout)['keys']]
    assert rows == ([] if kind is None else [('KEY', 2, [None, kind])])
