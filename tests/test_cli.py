import json
import os
import shutil
from pathlib import Path
import subprocess
import sys

import pytest

FIXTURES = Path(__file__).parent / 'fixtures'


def cli(*args, path=None):
    env = os.environ.copy()
    if path is not None:
        env['PATH'] = path
    return subprocess.run([sys.executable, '-m', 'env_twinread.cli', *map(str, args)],
                          capture_output=True, text=True, env=env, timeout=35)


def test_hash_json_and_parser_order():
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    result = cli(FIXTURES / 'hash.env', '--json', '--parsers', 'node,python-dotenv')
    assert result.returncode == 1
    data = json.loads(result.stdout)
    assert data['tool'] == 'env-twinread'
    assert data['version'] == '0.2.1'
    assert list(data['parsers']) == ['python-dotenv', 'node']
    assert data['summary'] == {'keys': 1, 'differ': 1, 'exit_code': 1}
    assert data['keys'][0]['key'] == 'PASS'
    assert data['keys'][0]['groups'][1]['kind'] == 'cut_at_hash'
    assert all('value' not in group for group in data['keys'][0]['groups'])


def test_single_parser_cannot_compare():
    result = cli(FIXTURES / 'hash.env', '--parsers', 'python-dotenv', '--json')
    assert result.returncode == 2
    assert json.loads(result.stdout)['summary']['exit_code'] == 2


@pytest.mark.parametrize('args', [('--parsers', 'foo'), ('--parsers', 'python-dotenv,'), ('--unknown',)])
def test_bad_argument_exits_three(args):
    assert cli(FIXTURES / 'hash.env', *args).returncode == 3


def test_missing_file_exits_three():
    assert cli(FIXTURES / 'missing.env').returncode == 3


def test_equal_and_error_exit_codes():
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    assert cli(FIXTURES / 'empty.env', '--parsers', 'python-dotenv,node').returncode == 0
    result = cli(FIXTURES / 'multiline.env', '--parsers', 'python-dotenv,node,kubectl', '--json')
    if json.loads(result.stdout)['parsers']['kubectl']['status'] == 'skipped':
        pytest.skip('kubectl unavailable')
    assert result.returncode == 1
    assert json.loads(result.stdout)['summary']['differ'] == 0


@pytest.mark.parametrize('format_args', [(), ('--json',)])
def test_secret_hidden_by_default_and_visible_on_request(format_args):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    args = (FIXTURES / 'secret.env', '--parsers', 'python-dotenv,node', *format_args)
    hidden = cli(*args)
    visible = cli(*args, '--show-values')
    for secret in ('Zq9', 'topsecret'):
        assert secret not in hidden.stdout + hidden.stderr
        assert secret in visible.stdout
    if format_args:
        row = json.loads(visible.stdout)['keys'][0]
        assert any('value' in group for group in row['groups'])


@pytest.mark.parametrize('format_args', [(), ('--json',)])
def test_multiline_raw_error_hidden(format_args):
    result = cli(FIXTURES / 'multiline.env', '--parsers', 'python-dotenv,kubectl', *format_args)
    if ('skipped: kubectl (' in result.stdout or
            (format_args and json.loads(result.stdout)['parsers']['kubectl']['status'] == 'skipped')):
        pytest.skip('kubectl unavailable')
    assert 'line2' not in result.stdout + result.stderr
    assert 'invalid key name at line 2' in result.stdout
    shown = cli(FIXTURES / 'multiline.env', '--parsers', 'python-dotenv,kubectl',
                *format_args, '--show-values')
    assert 'line2' in shown.stdout


def test_missing_executables_are_skipped_and_exit_two(tmp_path):
    result = cli(FIXTURES / 'hash.env', '--json', path=str(tmp_path))
    assert result.returncode == 2
    data = json.loads(result.stdout)
    assert data['parsers']['python-dotenv']['status'] == 'ok'
    assert all(data['parsers'][name]['status'] == 'skipped'
               for name in ('node', 'dotenv', 'compose', 'kubectl'))


def test_text_has_counts_and_safe_group_descriptions():
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    result = cli(FIXTURES / 'hash.env', '--parsers', 'python-dotenv,node')
    assert 'PASS  (line 1)  2 different readings' in result.stdout
    assert "value stops at '#'" in result.stdout
    assert '1 of 1 keys read differently.' in result.stdout


def test_text_says_nothing_compared_when_one_parser_runs():
    result = cli(FIXTURES / 'hash.env', '--parsers', 'python-dotenv')
    assert result.returncode == 2
    assert 'nothing was compared' in result.stdout
    assert 'read the same' not in result.stdout


# SPEC.md acceptance table 2: groups per differing key ("kind:parsers", group A first) and exit code.
D = 'python-dotenv,compose'
INNER = ['A:python-dotenv,compose', 'other:node', 'backslashes:dotenv', 'quotes_kept:kubectl']
KUBE_QUOTES = ['A:python-dotenv,node,dotenv,compose', 'quotes_kept:kubectl']
ACCEPTANCE = {
    'hash': ({'PASS': ['A:python-dotenv,compose,kubectl', 'cut_at_hash:node,dotenv']}, 1),
    'hash_sp': ({'A': ['A:python-dotenv,node,dotenv,compose', 'comment_kept:kubectl']}, 1),
    'dq': ({'A': KUBE_QUOTES}, 1), 'dq_esc': ({'A': KUBE_QUOTES}, 1),
    'sq': ({'A': KUBE_QUOTES}, 1), 'sq_esc': ({'A': KUBE_QUOTES}, 1),
    'expand': ({'A': ['A:node,dotenv,kubectl', 'expanded:' + D]}, 1),
    'backtick': ({'A': ['A:python-dotenv,compose,kubectl', 'backticks:node,dotenv']}, 1),
    'trail': ({'A': ['A:python-dotenv,node,dotenv,compose', 'whitespace:kubectl']}, 1),
    'dollars': ({'A': ['A:python-dotenv,node,dotenv,kubectl', 'dollar_escape:compose']}, 1),
    'inner_dq': ({'A': INNER}, 1),
    'noval': ({'NOVAL': ['A:node,dotenv,compose', 'extra:python-dotenv', 'extra:kubectl']}, 1),
    'colon': ({'A': ['A:python-dotenv,node', 'extra:dotenv,compose']}, 1),
    'bom': ({'A': ['A:python-dotenv,dotenv,compose,kubectl', 'absent:node'],
             '\ufeffA': ['A:python-dotenv,dotenv,compose,kubectl', 'extra:node']}, 1),
    'export': ({}, 1), 'dup': ({}, 1), 'multiline': ({}, 1), 'spaced': ({}, 1),
    'crlf': ({}, 0), 'empty': ({}, 0),
    'demo': ({'APP_NAME': KUBE_QUOTES,
              'DATABASE_URL': ['A:python-dotenv,compose,kubectl', 'cut_at_hash:node,dotenv'],
              'SESSION_KEY': KUBE_QUOTES,
              'LOG_DIR': ['A:node,dotenv,kubectl', 'expanded:' + D],
              'GREETING': INNER,
              'API_TOKEN': ['A:python-dotenv,node,dotenv,compose', 'whitespace:kubectl']}, 1),
}


@pytest.mark.parametrize('fixture', ACCEPTANCE)
def test_spec_acceptance_with_all_parsers(fixture):
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    env = os.environ.copy()
    env.pop('TWINREAD_UNSET', None)
    result = subprocess.run([sys.executable, '-m', 'env_twinread.cli', str(FIXTURES / f'{fixture}.env'), '--json'],
                            capture_output=True, text=True, env=env, timeout=60)
    data = json.loads(result.stdout)
    node = data['parsers']['node']
    if node['status'] == 'skipped':
        pytest.skip('SPEC expectations use Node 24')
    assert node['status'] == 'ok', node
    if not node.get('version', '').startswith('v24.'):
        pytest.skip('SPEC expectations use Node 24')
    skipped = [name for name, p in data['parsers'].items() if p['status'] == 'skipped']
    if skipped:
        pytest.skip(f'parsers unavailable: {skipped}')
    rows, code = ACCEPTANCE[fixture]
    got = {row['key']: [f"{g['kind'] or 'A'}:{','.join(g['parsers'])}" for g in row['groups']]
           for row in data['keys']}
    assert got == rows
    assert list(got) == list(rows)  # key order follows line numbers
    assert result.returncode == code
    errors = [name for name, p in data['parsers'].items() if p['status'] == 'error']
    assert errors == (['kubectl'] if fixture in ('colon', 'export', 'dup', 'multiline', 'spaced') else [])
