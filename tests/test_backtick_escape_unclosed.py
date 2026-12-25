"""Backtick values, backslash escapes, and quotes that are never closed.

All inputs are synthetic strings; no real .env file is read. The value pairs were
read by the real parsers from the line shown in each comment.
"""

import json
from pathlib import Path
import shutil

import pytest

from env_twinread.compare import classify

from test_review_fixes import run_cli

NODE_MODULES = Path(__file__).parent.resolve() / 'node_modules'


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    # A=`"x"` and A=`'x'`: the quotes are part of the value for every parser.
    ('`"x"`', '"x"', 'backticks'),
    ("`'x'`", "'x'", 'backticks'),
    ('"x"', '`"x"`', 'backticks'),
    # kubectl also keeps the spaces around the backticks.
    ('a', '  `a`  ', 'backticks'),
    (' a ', '` a ` ', 'backticks'),
    # The same difference when group A is the one with the backticks and spaces.
    ('  `a`  ', 'a', 'backticks'),
    ('` a ` ', ' a ', 'backticks'),
    (' `"x"` ', '"x"', 'backticks'),
    # A=`a`#n: the comment is also kept or dropped, like after other quotes.
    ('`a`#n', 'a', 'cut_at_hash'),
    ('`a`# costs $5', 'a', 'cut_at_hash'),
    ('a', '`a`#n', 'comment_kept'),
    ('a#b', '`a#b` # costs $5', 'comment_kept'),
    ('a\\tb', ' `a\\tb` # n', 'comment_kept'),
    # Text after the closing backtick that is not a comment.
    ('`a` b', 'a', 'other'),
    ('a', '`a` b', 'other'),
    ('b', '`a`#n', 'other'),
])
def test_backtick_kind(a, x, kind):
    assert classify(a, x) == kind


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    # A="\"x\"": npm dotenv keeps the backslashes, and kubectl the outer quotes too.
    ('\\"x\\"', '"x"', 'backslashes'),
    ("\\'x\\'", "'x'", 'backslashes'),
    ('"x"', '"\\"x\\""', 'quotes_kept'),
    ('"x\ty"', '"\\"x\\ty\\""', 'quotes_kept'),
    ('"\\x$y"', '"\\"\\\\x\\$y\\""', 'quotes_kept'),
    ("'x'", "'\\'x\\''", 'quotes_kept'),
    # A="\"\\t\"", A="\"\\$\"" and A="\"\\\\\"": the decoded value still has a backslash.
    (r'"\t"', r'"\"\\t\""', 'quotes_kept'),
    (r'"\$"', r'"\"\\$\""', 'quotes_kept'),
    (r'"\\"', r'"\"\\\\\""', 'quotes_kept'),
    (r'\"\\t\"', r'"\t"', 'backslashes'),
    (r'\"\\$\"', r'"\$"', 'backslashes'),
    (r'\"\\\\\"', r'"\\"', 'backslashes'),
    # A="'x'" and A='"x"'
    ("'x'", '"\'x\'"', 'quotes_kept'),
    ('"x"', "'\"x\"'", 'quotes_kept'),
    # Still unrelated values, or the same text in other quotes.
    ('"x"', '"\\"y\\""', 'other'),
    ("'x'", '"x"', 'other'),
    # Escapes in the other listed forms.
    ('a\tb', 'a\\tb', 'backslashes'),
    ('a\\b', 'a\\\\b', 'backslashes'),
    ('a\\$b', 'a$b', 'backslashes'),
    ('a\\$b', '"a\\$b"', 'quotes_kept'),
])
def test_escape_kind(a, x, kind):
    assert classify(a, x) == kind


@pytest.mark.parametrize(('a', 'x', 'kind'), [
    # A="open # say "hi": both readings keep the unclosed quote; only the comment differs.
    ('"open', '"open # say "hi"', 'comment_kept'),
    ("'open", "'open # it's'", 'comment_kept'),
    ('"open', ' "open#"', 'comment_kept'),
    ('"open # note', '"open', 'cut_at_hash'),
    ('"x\\nB', '"x\nB', 'backslashes'),
    # A="x" # say "hi": the last quote belongs to the comment here as well.
    ('x', '"x" # say "hi"', 'comment_kept'),
    ('"x"', '"\\"x\\"" # say "hi"', 'comment_kept'),
    ('it\'s', "'it\\'s' # it's'", 'comment_kept'),
    # Node pairs the first two quotes; kubectl keeps the line as it is.
    ('open # say ', '"open # say "hi"', 'quotes_kept'),
])
def test_unclosed_quote_kind(a, x, kind):
    assert classify(a, x) == kind


def _report(tmp_path, content, parsers):
    path = tmp_path / 'synthetic.env'
    path.write_text(content, encoding='utf-8')
    if 'dotenv' in parsers.split(','):
        if not NODE_MODULES.is_dir():
            pytest.skip('npm dotenv unavailable')
        (tmp_path / 'node_modules').symlink_to(NODE_MODULES, target_is_directory=True)
    result = run_cli(path, '--json', '--parsers', parsers)
    report = json.loads(result.stdout)
    for name, entry in report['parsers'].items():
        if entry['status'] == 'skipped':
            pytest.skip(f'{name} unavailable')
    return report, result


def _kinds(report):
    return {row['key']: (row['line'], {name: group['kind'] for group in row['groups']
                                       for name in group['parsers']})
            for row in report['keys']}


@pytest.mark.parametrize(('content', 'kinds'), [
    ('A=`"x"`\n', {'python-dotenv': None, 'node': 'backticks', 'dotenv': 'backticks',
                   'kubectl': None}),
    ('A=`x`#note\n', {'python-dotenv': None, 'node': 'cut_at_hash', 'dotenv': 'cut_at_hash',
                      'kubectl': None}),
    ('A="\\"x\\""\n', {'python-dotenv': None, 'node': 'other', 'dotenv': 'backslashes',
                       'kubectl': 'quotes_kept'}),
    ('A="a\\tb"\n', {'python-dotenv': 'backslashes', 'node': None, 'dotenv': None,
                     'kubectl': 'quotes_kept'}),
])
def test_cli_kind_of_each_parser(tmp_path, content, kinds):
    parsers = 'python-dotenv,node,dotenv,kubectl'
    report, _ = _report(tmp_path, content, parsers)
    assert _kinds(report) == {'A': (1, kinds)}


def test_cli_unclosed_quote_before_quoted_comment(tmp_path):
    report, _ = _report(tmp_path, 'A="open # say "hi"\n', 'dotenv,kubectl')
    assert _kinds(report) == {'A': (1, {'dotenv': None, 'kubectl': 'comment_kept'})}


@pytest.mark.parametrize('quote', ['"', "'"])
def test_cli_unclosed_quote_error_is_redacted_and_later_keys_keep_their_line(tmp_path, quote):
    content = f'A={quote}s3cr3t\nB=1#x\n'
    report, result = _report(tmp_path, content, 'python-dotenv,node,compose,kubectl')
    assert result.returncode == 1
    # compose rejects the file and python-dotenv drops the line; Node and kubectl keep the quote.
    assert report['parsers']['compose']['status'] == 'error'
    assert report['parsers']['compose']['error'] == (
        'failed (rerun with --show-values to see the message)')
    assert _kinds(report) == {
        'A': (1, {'node': None, 'kubectl': None, 'python-dotenv': 'absent'}),
        'B': (2, {'python-dotenv': None, 'kubectl': None, 'node': 'cut_at_hash'}),
    }
    assert 's3cr3t' not in result.stdout + result.stderr


def test_cli_unclosed_backtick_is_read_the_same(tmp_path):
    report, result = _report(tmp_path, 'A=`open\nB=1\n', 'python-dotenv,node,dotenv,compose,kubectl')
    assert result.returncode == 0
    assert report['keys'] == []
    assert {entry['status'] for entry in report['parsers'].values()} == {'ok'}
