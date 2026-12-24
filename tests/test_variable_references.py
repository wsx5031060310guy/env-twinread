"""References to undefined variables, escaped '\\$VAR', and self or circular references.

All inputs are synthetic strings; no real .env file is read.
"""

import json
import os
import shutil
import time

import pytest

from env_twinread.compare import classify

from test_review_fixes import run_cli


@pytest.mark.parametrize(('text', 'expanded'), [
    # Undefined references next to a '$' that stays.
    ('\\$X ${U}', '\\$X '),
    ('\\$X ${U}', '$X '),
    ('${U} costs $5', ' costs $5'),
    ('$${U}', '$'),
    ('a$$b ${U}', 'a$b '),
    # The expanded text happens to start and end with a quote.
    ("${U}'x'", "'x'"),
    ('$U"x"', '"x"'),
    # python-dotenv ends '${U:-${V}}' at the first '}' and leaves '${V}'.
    ('${U:-${V}}', '${V}'),
    # Self and circular references: one round is replaced, the escaped '$X' stays.
    ('${A}\\$X', '\\$X'),
    ('${A}\\$X', '\\$X\\$X'),
    ('$A:$A:\\$A', '::$A'),
])
def test_expansion_is_reported_when_a_dollar_or_quote_remains(text, expanded):
    assert classify(text, expanded) == 'expanded'
    assert classify(expanded, text) == 'not_expanded'


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    # The same references on both sides: nothing was expanded.
    ('\\$X', '$X', 'backslashes'),
    ('\\${X}/a', '${X}/a', 'backslashes'),
    ('${X}', '"${X}"', 'quotes_kept'),
    ('$${X}', '${X}', 'dollar_escape'),
    ('${X}', '${X} # $Y', 'comment_kept'),
    ('${X}#$Y', '${X}', 'cut_at_hash'),
    ('${X}', '${X} ', 'whitespace'),
    # An unclosed '${' is plain text, not a reference.
    ('${X', '${X # comment', 'comment_kept'),
    ('${X # comment', '${X', 'cut_at_hash'),
    ('${X', '${X ', 'whitespace'),
    ('${X', '"${X"', 'quotes_kept'),
    ('$A ${X', '$A ${X # comment', 'comment_kept'),
    # The surrounding text does not match, so expansion does not explain it.
    ('a${U}\\$X', 'b\\$X', 'other'),
    ('a ${U} b ${U} c $5', 'a c $5', 'other'),
    ('ab${U}bc$5', 'abc$5', 'other'),
])
def test_other_differences_with_references_keep_their_kind(a, x, kind):
    assert classify(a, x) == kind


@pytest.mark.parametrize('text', [
    '${' * 50_000 + '$5',
    '${A}' * 50_000 + '$5',
    '$A' * 50_000 + '\\$5',
], ids=['unclosed', 'braces', 'plain'])
def test_long_values_are_classified_quickly(text):
    started = time.monotonic()
    classify(text, 'x$5')
    classify('x$5', text)
    assert time.monotonic() - started < 5


@pytest.mark.parametrize('reference', ['${X%05d}', '$X%05d', '${X%05d:-${Y}}'],
                         ids=['braces', 'plain', 'nested'])
def test_many_distinct_references_are_classified_quickly(reference):
    value = ' '.join(reference % number for number in range(50_000))
    started = time.monotonic()
    assert classify(value + '${UNSET}', value) == 'expanded'
    assert classify(value, value + '${UNSET}') == 'not_expanded'
    assert time.monotonic() - started < 5


def _kinds(tmp_path, content, parsers):
    path = tmp_path / 'synthetic.env'
    path.write_text(content)
    env = {key: value for key, value in os.environ.items() if not key.startswith('TWINREAD_')}
    report = json.loads(run_cli(path, '--json', '--parsers', parsers, env=env).stdout)
    for name in parsers.split(','):
        if report['parsers'][name]['status'] == 'skipped':
            pytest.skip(f'{name} unavailable')
        assert report['parsers'][name]['status'] == 'ok', report
    return {row['key']: [group['kind'] for group in row['groups']] for row in report['keys']}


CONTENTS = pytest.mark.parametrize(('content', 'keys'), [
    ('A="\\$TWINREAD_X ${TWINREAD_UNSET}"\n', ['A']),
    ('A="${TWINREAD_UNSET}\'x\'"\n', ['A']),
    ('TWINREAD_A="${TWINREAD_A}\\$X"\n', ['TWINREAD_A']),
    ('TWINREAD_A="${TWINREAD_B}\\$X"\nTWINREAD_B="${TWINREAD_A}\\$X"\n',
     ['TWINREAD_A', 'TWINREAD_B']),
], ids=['escaped-and-undefined', 'quote-left', 'self', 'circular'])


@CONTENTS
@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_cli_python_dotenv_expansion_against_node(tmp_path, content, keys):
    assert _kinds(tmp_path, content, 'python-dotenv,node') == {
        key: [None, 'not_expanded'] for key in keys}


@CONTENTS
@pytest.mark.skipif(not all(shutil.which(name) for name in ('node', 'docker')),
                    reason='node or docker unavailable')
def test_cli_compose_expansion_against_node(tmp_path, content, keys):
    assert _kinds(tmp_path, content, 'node,compose') == {key: [None, 'expanded'] for key in keys}
