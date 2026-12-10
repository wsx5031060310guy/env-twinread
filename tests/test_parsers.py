import os
from pathlib import Path
import shutil
import subprocess

import pytest

from env_twinread.parsers import parse

FIXTURES = Path(__file__).parent / 'fixtures'

# Literal expected readings from SPEC.md, keyed by parser and fixture.
EXPECTED = {
    'python-dotenv': {
        'hash': {'PASS': 'abc#123'}, 'hash_sp': {'A': 'abc'},
        'dq': {'A': 'quoted'}, 'dq_esc': {'A': 'a\nb'},
        'sq': {'A': 'single $HOME'}, 'sq_esc': {'A': 'a\\nb'},
        'expand': {'A': '/x'}, 'backtick': {'A': '`tick`'},
        'trail': {'A': 'value'}, 'dollars': {'A': 'a$$b'},
        'inner_dq': {'A': 'say "hi"'}, 'noval': {'NOVAL': None, 'B': '1'},
        'colon': {}, 'bom': {'A': 'bom'}, 'export': {'A': '1'},
        'dup': {'A': 'second'}, 'multiline': {'A': 'line1\nline2'},
        'spaced': {'A': 'spaced'}, 'crlf': {'A': 'crlf', 'B': '2'},
        'empty': {'A': ''},
    },
    'node': {
        'hash': {'PASS': 'abc'}, 'hash_sp': {'A': 'abc'},
        'dq': {'A': 'quoted'}, 'dq_esc': {'A': 'a\nb'},
        'sq': {'A': 'single $HOME'}, 'sq_esc': {'A': 'a\\nb'},
        'expand': {'A': '${TWINREAD_UNSET}/x'}, 'backtick': {'A': 'tick'},
        'trail': {'A': 'value'}, 'dollars': {'A': 'a$$b'},
        'inner_dq': {'A': 'say \\'}, 'noval': {'B': '1'},
        'colon': {}, 'bom': {'\ufeffA': 'bom'}, 'export': {'A': '1'},
        'dup': {'A': 'second'}, 'multiline': {'A': 'line1\nline2'},
        'spaced': {'A': 'spaced'}, 'crlf': {'A': 'crlf', 'B': '2'},
        'empty': {'A': ''},
    },
    'dotenv': {
        'hash': {'PASS': 'abc'}, 'hash_sp': {'A': 'abc'},
        'dq': {'A': 'quoted'}, 'dq_esc': {'A': 'a\nb'},
        'sq': {'A': 'single $HOME'}, 'sq_esc': {'A': 'a\\nb'},
        'expand': {'A': '${TWINREAD_UNSET}/x'}, 'backtick': {'A': 'tick'},
        'trail': {'A': 'value'}, 'dollars': {'A': 'a$$b'},
        'inner_dq': {'A': 'say \\"hi\\"'}, 'noval': {'B': '1'},
        'colon': {'A': 'b'}, 'bom': {'A': 'bom'}, 'export': {'A': '1'},
        'dup': {'A': 'second'}, 'multiline': {'A': 'line1\nline2'},
        'spaced': {'A': 'spaced'}, 'crlf': {'A': 'crlf', 'B': '2'},
        'empty': {'A': ''},
    },
    'compose': {
        'hash': {'PASS': 'abc#123'}, 'hash_sp': {'A': 'abc'},
        'dq': {'A': 'quoted'}, 'dq_esc': {'A': 'a\nb'},
        'sq': {'A': 'single $HOME'}, 'sq_esc': {'A': 'a\\nb'},
        'expand': {'A': '/x'}, 'backtick': {'A': '`tick`'},
        'trail': {'A': 'value'}, 'dollars': {'A': 'a$b'},
        'inner_dq': {'A': 'say "hi"'}, 'noval': {'B': '1'},
        'colon': {'A': 'b'}, 'bom': {'A': 'bom'}, 'export': {'A': '1'},
        'dup': {'A': 'second'}, 'multiline': {'A': 'line1\nline2'},
        'spaced': {'A': 'spaced'}, 'crlf': {'A': 'crlf', 'B': '2'},
        'empty': {'A': ''},
    },
    'kubectl': {
        'hash': {'PASS': 'abc#123'}, 'hash_sp': {'A': 'abc #123'},
        'dq': {'A': '"quoted"'}, 'dq_esc': {'A': '"a\\nb"'},
        'sq': {'A': "'single $HOME'"}, 'sq_esc': {'A': "'a\\nb'"},
        'expand': {'A': '${TWINREAD_UNSET}/x'}, 'backtick': {'A': '`tick`'},
        'trail': {'A': 'value   '}, 'dollars': {'A': 'a$$b'},
        'inner_dq': {'A': '"say \\"hi\\""'},
        'noval': {'NOVAL': '', 'B': '1'},
        'bom': {'A': 'bom'}, 'crlf': {'A': 'crlf', 'B': '2'},
        'empty': {'A': ''},
    },
}


@pytest.mark.parametrize('parser', EXPECTED)
@pytest.mark.parametrize('fixture', sorted(set().union(*(v.keys() for v in EXPECTED.values()))))
def test_fixture_reading(parser, fixture, monkeypatch):
    if fixture not in EXPECTED[parser]:
        pytest.skip('error case tested separately')
    if parser in ('node', 'dotenv') and not shutil.which('node'):
        pytest.skip('node unavailable')
    if parser == 'node':
        version = subprocess.run(['node', '--version'], capture_output=True, text=True, check=True).stdout
        if not version.startswith('v24.'):
            pytest.skip('SPEC expectations use Node 24')
    if parser == 'dotenv' and not (FIXTURES.parent / 'node_modules' / 'dotenv').exists():
        pytest.skip('npm dotenv unavailable')
    if parser == 'compose' and not shutil.which('docker'):
        pytest.skip('docker unavailable')
    if parser == 'kubectl' and not shutil.which('kubectl'):
        pytest.skip('kubectl unavailable')
    monkeypatch.delenv('TWINREAD_UNSET', raising=False)
    result = parse(parser, (FIXTURES / f'{fixture}.env').resolve())
    if result['status'] == 'skipped':
        pytest.skip(result['reason'])
    assert result['status'] == 'ok', result
    assert result['values'] == EXPECTED[parser][fixture]
    assert result['version']


@pytest.mark.parametrize(('fixture', 'message'), [
    ('colon', 'invalid key name at line 1'),
    ('export', 'invalid key name at line 1'),
    ('dup', 'duplicate key A'),
    ('multiline', 'invalid key name at line 2'),
    ('spaced', 'invalid key name at line 1'),
])
def test_kubectl_safe_error(fixture, message):
    if not shutil.which('kubectl'):
        pytest.skip('kubectl unavailable')
    result = parse('kubectl', (FIXTURES / f'{fixture}.env').resolve())
    assert result['status'] == 'error'
    assert result['error'] == message


def test_node_and_npm_parser_are_detected():
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    for parser in ('node', 'dotenv'):
        result = parse(parser, (FIXTURES / 'hash.env').resolve())
        if result['status'] == 'skipped':
            pytest.skip(result['reason'])
        assert result['status'] == 'ok'
        assert result['version']


def _compose_or_skip():
    if not shutil.which('docker'):
        pytest.skip('docker unavailable')


def test_compose_file_without_keys_reads_as_empty(tmp_path):
    _compose_or_skip()
    env = tmp_path / 'comments.env'
    env.write_text('# only a comment\n')
    result = parse('compose', env)
    if result['status'] == 'skipped':
        pytest.skip(result['reason'])
    assert result['status'] == 'ok', result
    assert result['values'] == {}


def test_compose_path_with_dollar_sign(tmp_path):
    _compose_or_skip()
    folder = tmp_path / 'a$HOME'
    folder.mkdir()
    env = folder / 'hash.env'
    env.write_bytes((FIXTURES / 'hash.env').read_bytes())
    result = parse('compose', env)
    if result['status'] == 'skipped':
        pytest.skip(result['reason'])
    assert result['status'] == 'ok', result
    assert result['values'] == {'PASS': 'abc#123'}
