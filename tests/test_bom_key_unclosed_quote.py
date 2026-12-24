"""Boundary cases: a BOM on a later line, unusual key names, and unclosed quotes.

All inputs are synthetic strings; no real .env file is read.
"""

import json
from pathlib import Path
import shutil

import pytest

from env_twinread.compare import compare

from test_review_fixes import run_cli

BOM = '﻿'


def _lines(content, **values):
    readings = {name.replace('_', '-'): {'status': 'ok', 'values': value}
                for name, value in values.items()}
    rows, _ = compare(readings, content)
    return {row['key']: row['line'] for row in rows}


# Joining two files leaves the second file's BOM in front of a later key. npm dotenv
# drops it as whitespace; python-dotenv and Node keep it in the key name.
@pytest.mark.parametrize('line', ['A=2#x', 'export A=2#x', 'A: 2#x', 'A="l1\nB=1"'])
@pytest.mark.parametrize('indent', ['', ' '])
def test_npm_dotenv_key_after_bom_on_later_line_keeps_its_line(line, indent):
    assert _lines(f'X=1\n{indent}{BOM}{line}\n', node={}, dotenv={'A': '2'}) == {'A': 2}


@pytest.mark.parametrize('line', ['A', 'A # note'])
def test_bare_key_with_bom_keeps_its_line(line):
    content = f'A=1\n{BOM}{line}\n'
    assert _lines(content, python_dotenv={'A': '1', BOM + 'A': None}, node={'A': '1'}) == {BOM + 'A': 2}


def test_plain_definition_wins_over_npm_dotenv_reading_of_bom_line():
    assert _lines(f'{BOM}X=1\n{BOM}#A=0\n{BOM}A=1\nA=2#x\n',
                  python_dotenv={'A': '2#x'}, dotenv={'A': '2'}) == {'A': 4}


@pytest.mark.parametrize('key', ['1A', '1', 'A-B', '-A', '1-A'])
@pytest.mark.parametrize('content', [
    'X=1\n' + BOM + '{key}=2#x\n',
    'X="open\n{key}: "x"\n',
    "X='open\n{key}: 'x' # note\n",
])
def test_key_starting_with_digit_or_containing_hyphen_keeps_its_line(key, content):
    assert _lines(content.format(key=key), node={}, dotenv={key: 'x'}) == {key: 2}


# The quote opened on line 1 is never closed on purpose; a later quote only looks
# like its end, so parsers disagree about which of these lines are definitions.
@pytest.mark.parametrize('quote', ['"', "'", '`'])
@pytest.mark.parametrize(('line', 'number'), [
    ('B: {q}x{q}', 2), ('# note\nB: {q}x{q}', 3), ('B: 1\nC={q}x{q}', 2),
    # A bare 'B' is not read by npm dotenv, so it is not the definition.
    ('B\nB: {q}x{q}', 3),
])
def test_colon_key_after_unclosed_quote_keeps_its_line(quote, line, number):
    content = f'A={quote}open\n{line.format(q=quote)}\n'
    assert _lines(content, node={}, dotenv={'B': 'x'}) == {'B': number}


@pytest.mark.parametrize(('line', 'value'), [("'B'=1#x", '1#x'), ('B # it`s', None)])
def test_python_dotenv_key_after_unclosed_quote_keeps_its_line(line, value):
    assert _lines(f'A=`open\n{line}\n', python_dotenv={'B': value}, node={}) == {'B': 2}


def test_definition_after_closed_multiline_value_still_wins():
    assert _lines('A="l1\nB: 1"\nB: 2#x\n', dotenv={'B': '2'}, compose={'B': '2#x'}) == {'B': 3}


@pytest.mark.skipif(not shutil.which('node')
                    or not (Path(__file__).parent / 'node_modules' / 'dotenv').exists(),
                    reason='node or npm dotenv unavailable')
@pytest.mark.parametrize(('content', 'key'), [
    (f'X=1\n{BOM}A=2\n', 'A'),
    (f'X=1\n{BOM}1A-B=2\n', '1A-B'),
    ('X="open\nB: "x"\n', 'B'),
])
def test_cli_reports_line_of_key_only_npm_dotenv_reads(tmp_path, content, key):
    path = tmp_path / 'synthetic.env'
    path.write_text(content, encoding='utf-8')
    (tmp_path / 'node_modules').symlink_to(
        Path(__file__).parent.resolve() / 'node_modules', target_is_directory=True)
    result = run_cli(path, '--json', '--parsers', 'node,dotenv')
    assert result.returncode == 1
    assert {row['key']: row['line'] for row in json.loads(result.stdout)['keys']}[key] == 2
