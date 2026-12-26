import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

import pytest

from env_twinread import cli, parsers
from env_twinread.parsers import parse
from env_twinread.suggest import suggest

FIXTURES = Path(__file__).parent / 'fixtures'
PY_NODE = ('--libs', 'python-dotenv,node')

needs_node = pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
posix_only = pytest.mark.skipif(os.name != 'posix', reason='uses POSIX modes and signals')


@pytest.fixture(autouse=True)
def beside_node_modules(monkeypatch):
    # dotenv is looked up beside the file, in the working directory, then in the user's cache.
    # The files here live in tmp_path, so run beside tests/node_modules instead of relying on that cache.
    monkeypatch.chdir(FIXTURES.parent)


def need(*names):
    for name in names:
        reading = parse(name, FIXTURES / 'empty.env')
        if reading['status'] == 'skipped':
            pytest.skip(f"{name} unavailable: {reading['reason']}")


def run(*args, **env):
    return subprocess.run([sys.executable, '-m', 'env_twinread.cli', *map(str, args)],
                          capture_output=True, text=True, encoding='utf-8', timeout=120,
                          env={**os.environ, 'PYTHONIOENCODING': 'utf-8', **env})


def write(directory, text, name='app.env'):
    path = directory / name
    path.write_bytes(text.encode())
    return path


def suggestions(path, *args, **env):
    result = run(path, '--suggest', '--json', *args, **env)
    assert result.returncode in (0, 1, 2), result.stderr
    return json.loads(result.stdout)['suggestions']


def assert_hidden(text, value):
    for start in range(max(len(value) - 3, 1)):
        assert value[start:start + 4] not in text


@needs_node
def test_quotes_fix_a_hash_and_the_rewritten_file_agrees(tmp_path):
    path = write(tmp_path, 'PASS=abc#123\n')
    result = run(path, *PY_NODE, '--suggest')
    assert result.returncode == 1
    assert ('--want python-dotenv: wrap the value in single quotes  '
            '-- verified with python-dotenv, node') in result.stdout
    chosen = suggestions(path, *PY_NODE, '--want', 'python-dotenv', '--show-values')['keys'][0]
    assert chosen['status'] == 'verified'
    assert chosen['replacement'] == "PASS='abc#123'"
    path.write_text(chosen['replacement'] + '\n')
    again = run(path, *PY_NODE, '--suggest')
    assert again.returncode == 0
    assert 'All 1 keys read the same.' in again.stdout
    assert 'Suggestions: nothing to change for python-dotenv, node.' in again.stdout


@needs_node
def test_a_tie_is_not_guessed_and_want_decides(tmp_path):
    path = write(tmp_path, 'PASS=abc#123\n')
    entry = suggestions(path, *PY_NODE)['keys'][0]
    assert (entry['status'], entry['reason']) == ('choose', 'tie')
    assert 'text' not in entry
    assert [option['want'] for option in entry['options']] == ['python-dotenv', 'node']
    assert 'choose the right one with --want' in run(path, *PY_NODE, '--suggest').stdout
    for name, value in (('python-dotenv', "PASS='abc#123'"), ('node', 'PASS=abc')):
        entry = suggestions(path, *PY_NODE, '--want', name, '--show-values')['keys'][0]
        assert (entry['status'], entry['replacement']) == ('verified', value)


def test_majority_wins_and_a_majority_without_a_value_is_not_guessed(tmp_path):
    need('node', 'dotenv')
    libs = ('--libs', 'python-dotenv,node,dotenv')
    entry = suggestions(write(tmp_path, 'PASS=abc#123\n'), *libs, '--show-values')['keys'][0]
    assert entry['replacement'] == 'PASS=abc'
    assert 'use the value as node reads it now' in entry['text']
    entry = suggestions(write(tmp_path, 'NOVAL\nB=1\n'), *libs)['keys'][0]
    assert (entry['status'], entry['reason'], entry['options']) == ('choose', 'no_value', [])
    entry = suggestions(write(tmp_path, 'NOVAL\nB=1\n'), *libs, '--want', 'node')['keys'][0]
    assert (entry['status'], entry['want']) == ('no_value', 'node')


@pytest.mark.parametrize(('args', 'message'), [
    (('--suggest', '--want', 'nope'), 'unknown parser in --want: nope'),
    (('--suggest', '--want', 'node', '--libs', 'python-dotenv'), 'not in --libs'),
    (('--want', 'python-dotenv'), '--want needs --suggest'),
    (('--suggest', '--want', 'node'), 'did not read the file: node not found'),
])
def test_bad_want_exits_three(tmp_path, args, message):
    result = run(FIXTURES / 'hash.env', *args, PATH=str(tmp_path))
    assert result.returncode == 3
    assert message in result.stderr
    assert result.stdout == ''


@posix_only
@pytest.mark.parametrize('args', [(), ('--json',)])
def test_want_with_a_failing_parser_does_not_repeat_its_error(tmp_path, args):
    # kubectl reads each line of a multi-line value as a key, so its error can name one.
    directory = tmp_path / 'bin'
    directory.mkdir()
    program = directory / 'kubectl'
    program.write_text('''#!/bin/sh
if [ "$1" = version ]; then echo '{"clientVersion": {"gitVersion": "v1.34.0"}}'; exit 0; fi
echo 'error: cannot add key "Wq7Kd2Rm", another key by that name already exists in Data' >&2
exit 1
''')
    program.chmod(0o755)
    path = write(tmp_path, 'M="Pz5vLn\nWq7Kd2Rm\nWq7Kd2Rm\nHj8sTc"\n')
    result = run(path, '--libs', 'python-dotenv,kubectl', '--suggest', '--want', 'kubectl', *args,
                 PATH=f"{directory}:{os.environ['PATH']}")
    assert result.returncode == 3
    assert '--want kubectl did not read the file: it reported an error' in result.stderr
    assert result.stdout == ''
    assert_hidden(result.stderr, 'Wq7Kd2Rm')


@pytest.mark.parametrize('args', [(), ('--json',)])
def test_want_kubectl_lists_the_lines_it_needs_changed(tmp_path, args):
    need('node', 'kubectl')
    libs = ('--libs', 'python-dotenv,node,kubectl', '--suggest', '--want', 'kubectl')
    path = write(tmp_path, 'export A=1\nB=old\nB="Rm4Xt"\nM="Pz5vLn\nHj8sTc"\n')
    result = run(path, *libs, *args)
    assert result.returncode == 1, result.stderr
    for value in ('Rm4Xt', 'Pz5vLn', 'Hj8sTc'):
        assert_hidden(result.stdout + result.stderr, value)
    if args:
        report = json.loads(result.stdout)['suggestions']
        assert [change['line'] for change in report['file_changes']] == [1, 2, 4]
        entries = {entry['key']: entry['status'] for entry in report['keys']}
        assert entries == {'B': 'no_spelling', 'M': 'no_value'}
    else:
        assert "line 1: remove 'export'  (for kubectl)" in result.stdout
        assert 'line 2: remove it; line 3 defines the same key again' in result.stdout


@pytest.mark.parametrize('want', [(), ('--want', 'kubectl')])
@pytest.mark.parametrize('args', [(), ('--json',)])
def test_a_duplicate_line_inside_a_value_is_not_named(tmp_path, want, args):
    need('kubectl')
    path = write(tmp_path, 'M="Pz5vLn\nWq7Kd2Rm\nWq7Kd2Rm\nHj8sTc"\nQ=1\n')
    result = run(path, '--libs', 'python-dotenv,kubectl', '--suggest', *want, *args)
    assert result.returncode == 2
    assert 'put the value on one line' in result.stdout
    for value in ('Pz5vLn', 'Wq7Kd2Rm', 'Hj8sTc'):
        assert_hidden(result.stdout + result.stderr, value)


# Quoted and unquoted sources with every character that the parsers treat differently.
AWKWARD = {
    'hash': 'Wq7#Kd2',
    'single quote': "Wq7'Kd2#Rm",
    'double quote': 'Wq7"Kd2#Rm',
    'backslash': 'Wq7\\nKd2#Rm',
    'dollar': 'Wq7$Kd2#Rm',
    'spaces': '  Wq7Kd2#Rm  ',
    'newline': 'Wq7Kd\nRm4Xt#',
    'both quotes': 'Wq7\'Kd2"Rm#Xt',
    'everything': ' Wq7#Kd\'2R"m\\X$t\nPz5v ',
}


@needs_node
@pytest.mark.parametrize('libs', ['python-dotenv,node', 'python-dotenv,node,dotenv',
                                  'python-dotenv,node,compose', 'python-dotenv,node,kubectl'])
@pytest.mark.parametrize('name', AWKWARD)
def test_awkward_values_get_a_verified_spelling_or_a_clear_no(tmp_path, name, libs):
    names = libs.split(',')
    need(*names)
    value = AWKWARD[name]
    escaped = value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    for source in (f'K={value}\n', f'K="{escaped}"\n', f"K='{value}'\n"):
        path = write(tmp_path, source)
        report = suggestions(path, '--libs', libs, '--show-values')
        # A parser that rejects this source is named, and never listed as verified.
        assert set(names) == set(report['parsers']) | set(report['not_covered'])
        if not report['keys'] and len(report['parsers']) > 1:
            values = [parse(parser, path)['values']['K'] for parser in report['parsers']]
            assert len(set(values)) == 1
        for entry in report['keys']:
            for option in entry.get('options', [entry]):
                if option['status'] in ('verified', 'depends_on_environment'):
                    assert '$' in value or option['status'] == 'verified'
                    assert option['parsers'] == report['parsers']
                    fixed = write(tmp_path, option['replacement'] + '\n', 'fixed.env')
                    readings = [parse(parser, fixed) for parser in option['parsers']]
                    assert all(reading['status'] == 'ok' for reading in readings)
                    assert len({reading['values'][entry['key']] for reading in readings}) == 1
                else:
                    assert option['status'] in ('no_spelling', 'unverified', 'no_value', 'bad_key')


@needs_node
def test_no_spelling_is_said_plainly_with_the_best_group(tmp_path):
    path = write(tmp_path, '''K="Wq7'Kd2\\"Rm#Xt"\n''')
    result = run(path, *PY_NODE, '--suggest', '--want', 'python-dotenv')
    assert result.returncode == 1
    assert 'no spelling works for all of: python-dotenv, node\n  at most: ' in result.stdout
    assert 'verified with' not in result.stdout


@needs_node
def test_variable_references_are_never_guaranteed(tmp_path):
    path = write(tmp_path, 'D=${TWINREAD_DIR}/logs\n')
    for want, status in (('python-dotenv', 'depends_on_environment'), ('node', 'no_spelling')):
        result = run(path, *PY_NODE, '--suggest', '--want', want, TWINREAD_DIR='/srv')
        assert 'not guaranteed' in result.stdout
        assert 'verified with' not in result.stdout
        assert suggestions(path, *PY_NODE, '--want', want, TWINREAD_DIR='/srv')['keys'][0]['status'] == status


@needs_node
@pytest.mark.parametrize('value', ['Wq7Kd2#Rm4Xt', 'Wq7Kd2"Rm4#Xt', 'Wq7Kd2\\"Rm4 #Xt'])
@pytest.mark.parametrize('args', [(), ('--json',), ('--want', 'python-dotenv'), ('--want', 'node', '--json')])
def test_output_has_no_part_of_a_value(tmp_path, value, args):
    result = run(write(tmp_path, f'K={value}\nB="{value}"\n'), *PY_NODE, '--suggest', *args)
    assert result.returncode == 1
    assert 'uggestions' in result.stdout and 'verified' in result.stdout
    assert_hidden(result.stdout + result.stderr, value)
    shown = run(tmp_path / 'app.env', *PY_NODE, '--suggest', '--show-values', *args)
    assert 'Wq7Kd2' in shown.stdout


def test_kubectl_lines_come_first_and_then_the_values(tmp_path):
    need('node', 'kubectl')
    path = write(tmp_path, 'export A=1\nB=old\nC = 2\nB=Wq7Kd2\nQ="Rm4Xt"\nM="Pz5vLn\nHj8sTc"\n')
    libs = ('--libs', 'python-dotenv,node,kubectl')
    report = suggestions(path, *libs, '--show-values')
    changes = {change['line']: change['reason'] for change in report['file_changes']}
    assert list(changes) == [1, 2, 3, 6]
    assert changes[1] == "remove 'export'"
    assert 'line 4 defines the same key again' in changes[2]
    assert changes[3] == "remove the spaces around '='"
    assert 'one line' in changes[6]
    entries = {entry['key']: entry for entry in report['keys']}
    assert entries['Q']['status'] == 'verified'
    assert entries['Q']['replacement'] == 'Q=Rm4Xt'
    assert entries['Q']['parsers'] == ['python-dotenv', 'node', 'kubectl']
    assert entries['M']['status'] == 'no_spelling'
    assert entries['M']['best']['parsers'] == ['python-dotenv', 'node']
    text = run(path, *libs, '--suggest').stdout
    assert text.index('Change these lines first:') < text.index('Q  (line 5)  write only')
    for value in ('Wq7Kd2', 'Rm4Xt', 'Pz5vLn', 'Hj8sTc'):
        assert_hidden(text, value)
    fixed = write(tmp_path, 'A=1\nC=2\nB=Wq7Kd2\nQ=Rm4Xt\n', 'fixed.env')
    assert run(fixed, *libs).returncode == 0


@needs_node
def test_byte_order_mark_is_a_line_change(tmp_path):
    report = suggestions(FIXTURES / 'bom.env', *PY_NODE)
    assert [change['line'] for change in report['file_changes']] == [1]
    assert report['keys'] == []


@needs_node
def test_later_duplicate_is_the_line_to_change_and_export_is_kept(tmp_path):
    path = write(tmp_path, 'PASS=old\nexport PASS=abc#123\n')
    entry = suggestions(path, *PY_NODE, '--want', 'python-dotenv', '--show-values')['keys'][0]
    assert entry['line'] == 2
    assert entry['replacement'] == "export PASS='abc#123'"


@needs_node
def test_nothing_to_change_and_too_few_parsers(tmp_path):
    same = run(write(tmp_path, 'A=1\n'), *PY_NODE, '--suggest')
    assert same.returncode == 0
    assert 'Suggestions: nothing to change' in same.stdout
    alone = run(FIXTURES / 'hash.env', '--libs', 'python-dotenv', '--suggest')
    assert alone.returncode == 2
    assert 'No suggestion: fewer than 2 parsers can be compared.' in alone.stdout


@needs_node
def test_plain_output_does_not_mention_suggestions():
    assert 'uggest' not in run(FIXTURES / 'hash.env', *PY_NODE).stdout
    assert 'suggestions' not in json.loads(run(FIXTURES / 'hash.env', *PY_NODE, '--json').stdout)


@needs_node
def test_thirty_keys_are_checked_in_batches(tmp_path, monkeypatch):
    path = write(tmp_path, ''.join(f'K{i}=Wq{i}#Kd\n' for i in range(30)))
    calls = []
    real = parsers._run
    monkeypatch.setattr(parsers, '_run', lambda *args, **kwargs: calls.append(1) or real(*args, **kwargs))
    readings = {name: parse(name, path) for name in ('python-dotenv', 'node')}
    calls.clear()
    started = time.monotonic()
    report = suggest(path, readings, path.read_text())
    assert time.monotonic() - started < 30
    assert len(report['keys']) == 30
    assert all(option['status'] == 'verified' for entry in report['keys'] for option in entry['options'])
    assert len(calls) <= 10  # not one per key


def test_a_dotenv_copy_next_to_the_file_is_used_for_checking(tmp_path):
    need('node', 'dotenv')
    package = tmp_path / 'node_modules' / 'dotenv'
    (package / 'lib').mkdir(parents=True)
    (package / 'package.json').write_text('{"name": "dotenv", "version": "0.0.1", "main": "lib/main.js"}')
    (package / 'lib' / 'main.js').write_text(
        'exports.parse = b => Object.fromEntries(String(b).split("\\n").filter(l => /^\\w+=/.test(l))'
        '.map(l => [l.split("=")[0], l.slice(l.indexOf("=") + 1).replace(/^@|@$/g, "")]));')
    entry = suggestions(write(tmp_path, 'K=@Wq7Kd2@\n'), '--libs', 'python-dotenv,dotenv',
                        '--want', 'dotenv', '--show-values')['keys'][0]
    assert (entry['status'], entry['replacement']) == ('verified', 'K=Wq7Kd2')


FAKE_NODE = '''#!/bin/sh
case "$3" in
  *candidate.env) %s ;;
  *) echo '{"version": "v24.0.0", "values": {"PASS": "Wq7"}}' ;;
esac
'''


def fake_node(tmp_path, action):
    directory = tmp_path / 'bin'
    directory.mkdir()
    program = directory / 'node'
    program.write_text(FAKE_NODE % action)
    program.chmod(0o755)
    temporary = tmp_path / 'tmp'
    temporary.mkdir()
    path = write(tmp_path, 'PASS=Wq7#Kd2Rm\n')
    return path, temporary, {'PATH': f"{directory}:{os.environ['PATH']}", 'TMPDIR': str(temporary)}


@posix_only
@pytest.mark.parametrize('args', [(), ('--json',)])
def test_a_failing_parser_leaks_nothing_and_leaves_nothing(tmp_path, args):
    path, temporary, env = fake_node(tmp_path, 'cat "$3" >&2; exit 1')
    before = path.read_bytes()
    result = run(path, *PY_NODE, '--suggest', *args, **env)
    assert result.returncode == 1
    assert 'node failed while the spellings were checked' in result.stdout
    assert 'verified with' not in result.stdout
    assert_hidden(result.stdout + result.stderr, 'Wq7#Kd2Rm')
    assert path.read_bytes() == before
    assert list(temporary.iterdir()) == []


REJECTED = '{ echo "Command \'parse\' returned non-zero exit status 1" >&2; exit 1; }'


@posix_only
@pytest.mark.parametrize(('rejected', 'status'), [("^PASS='", 'verified'), ('^PASS=', 'no_spelling')])
def test_a_rejected_spelling_is_not_taken_for_a_broken_parser(tmp_path, rejected, status):
    # The parser exits with an error that reads like one from Python's subprocess module.
    path, temporary, env = fake_node(tmp_path, f'''
    ! grep "{rejected}" "$3" >/dev/null || {REJECTED}
    if grep '^A=1' "$3" >/dev/null; then echo '{{"version": "v24.0.0", "values": {{"A": "1"}}}}'
    elif grep '^PASS="' "$3" >/dev/null; then echo '{{"version": "v24.0.0", "values": {{"PASS": "Wq7#Kd2Rm"}}}}'
    else echo '{{"version": "v24.0.0", "values": {{"PASS": "Wq7"}}}}'
    fi''')
    report = suggestions(path, *PY_NODE, '--want', 'python-dotenv', **env)
    assert report['status'] == 'ok', report.get('reason')
    entry = report['keys'][0]
    assert entry['status'] == status
    if status == 'verified':
        assert (entry['spelling'], entry['parsers']) == ('double_quotes', ['python-dotenv', 'node'])
    else:
        assert entry['best']['parsers'] == ['python-dotenv']
        text = run(path, *PY_NODE, '--suggest', '--want', 'python-dotenv', **env).stdout
        assert 'no spelling works for all of: python-dotenv, node' in text
    assert list(temporary.iterdir()) == []


@posix_only
@pytest.mark.parametrize('stop', [signal.SIGINT, signal.SIGTERM])
def test_an_interrupt_removes_the_private_temporary_file(tmp_path, stop):
    path, temporary, env = fake_node(tmp_path, 'exec sleep 60')
    before = path.read_bytes()
    process = subprocess.Popen([sys.executable, '-m', 'env_twinread.cli', str(path), *PY_NODE, '--suggest'],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env={**os.environ, **env})
    try:
        deadline = time.monotonic() + 20
        while not (found := list(temporary.glob('*/candidate.env'))) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert found
        assert found[0].stat().st_mode & 0o777 == 0o600
        assert found[0].parent.stat().st_mode & 0o777 == 0o700
        while not found[0].stat().st_size and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)
        process.send_signal(stop)
        stdout, stderr = process.communicate(timeout=20)
    finally:
        process.kill()
        process.wait()
    assert process.returncode != 0
    assert_hidden(stdout + stderr, 'Wq7#Kd2Rm')
    assert list(temporary.iterdir()) == []
    assert path.read_bytes() == before


@needs_node
def test_a_timeout_stops_without_a_suggestion(tmp_path, monkeypatch, capsys):
    path = write(tmp_path, 'PASS=Wq7#Kd2Rm\n')
    before = path.read_bytes()
    temporary = tmp_path / 'tmp'
    temporary.mkdir()
    monkeypatch.setattr('tempfile.tempdir', str(temporary))
    real = parsers._run
    calls = []

    def run_or_time_out(args, env=None):
        if args[-1].endswith('candidate.env'):
            calls.append(args)
            raise subprocess.TimeoutExpired(args, 30)
        return real(args, env)

    monkeypatch.setattr(parsers, '_run', run_or_time_out)
    assert cli.main([str(path), *PY_NODE, '--suggest']) == 1
    output = capsys.readouterr()
    assert 'No suggestion: node stopped responding' in output.out
    assert 'verified with' not in output.out
    assert_hidden(output.out + output.err, 'Wq7#Kd2Rm')
    assert len(calls) == 1  # no further 30-second waits
    assert list(temporary.iterdir()) == []
    assert path.read_bytes() == before


@pytest.mark.parametrize(('text', 'names', 'status', 'replacement'), [
    # python-dotenv reads 'K' as K, on the same line or on another one.
    ("'K'=abc#123\n", 'python-dotenv,node', 'verified', "K='abc#123'"),
    ("K=1\n'K'=abc#123\n", 'python-dotenv,node', 'verified', "K='abc#123'"),
    # compose, and npm dotenv after a BOM, read the second line as K. K=1 is right, but that line undoes it.
    ('K=1\nK:x=abc#123\n', 'node,compose', 'unverified', None),
    ('K=1\n\ufeffexport K="a\\"b#c"\n', 'node,dotenv', 'unverified', None),
])
def test_two_names_for_one_key_are_checked_apart(tmp_path, text, names, status, replacement):
    # In one file the candidate for the other name would replace the one for K.
    need(*names.split(','))
    report = suggestions(write(tmp_path, text), '--libs', names, '--show-values')
    entries = {entry['key']: entry for entry in report['keys']}
    assert len(entries) == 2
    option = entries['K']['options'][0]
    assert option['want'] == names.split(',')[0]
    assert (option['status'], option.get('replacement')) == (status, replacement)


@pytest.mark.parametrize(('value', 'replacement'), [('"a"', 'export K=a'), ('"a\nb"', "export K='a\nb'")])
def test_an_option_for_the_same_line_does_not_reject_a_suggestion(tmp_path, value, replacement):
    # Only node reads the tab as part of the key; its option replaces the line, not the value of K.
    need('node', 'dotenv')
    path = write(tmp_path, f'export\tK={value}\n')
    report = suggestions(path, '--libs', 'python-dotenv,node,dotenv', '--show-values')
    entries = {entry['key']: entry for entry in report['keys']}
    assert (entries['K']['status'], entries['K']['replacement']) == ('verified', replacement)
    assert [option['want'] for option in entries['export\tK']['options']] == ['node']


@needs_node
@pytest.mark.parametrize(('text', 'want', 'verified'), [
    # Alone, X could keep its opening quote; the quote on the next line closes it.
    ("X='Wq7Kd2\nPASS=abc#123\nY='z'\n", 'node', ['X']),
    # B works only while the line for A is replaced too, and that spelling of A fails.
    ('B=\'abc\nA="x\\"y#z"\nB=abc#123\n', 'python-dotenv', []),
])
def test_a_spelling_that_other_lines_break_is_not_suggested(tmp_path, text, want, verified):
    path = write(tmp_path, text)
    report = suggestions(path, *PY_NODE, '--want', want, '--show-values')
    lines = path.read_text().splitlines()
    fixed = [entry for entry in report['keys'] if entry['status'] == 'verified']
    for entry in fixed:
        last = re.search(r'replace lines \d+-(\d+)', entry['text'])
        first, last = entry['line'], int(last.group(1)) if last else entry['line']
        lines[first - 1:last] = [entry['replacement']] + [''] * (last - first)
    target = write(tmp_path, '\n'.join(lines) + '\n', 'fixed.env')
    for entry in fixed:
        values = [parse(name, target)['values'].get(entry['key']) for name in ('python-dotenv', 'node')]
        assert values == [parse(want, path)['values'][entry['key']]] * 2
    assert [entry['key'] for entry in fixed] == verified


@needs_node
def test_an_option_that_needs_a_partial_spelling_is_not_verified(tmp_path):
    # The quote in A='x#y' closes the one on the line above, unless that line takes its partial spelling.
    path = write(tmp_path, "'K'='abc\nA=`x#y`\n")
    entries = {entry['key']: entry for entry in suggestions(path, *PY_NODE)['keys']}
    assert entries["'K'"]['options'][0]['status'] == 'no_spelling'
    assert {option['want']: option['status'] for option in entries['A']['options']}['node'] == 'unverified'
    alone = {entry['key']: entry['status'] for entry in suggestions(path, *PY_NODE, '--want', 'node')['keys']}
    assert alone['A'] == 'unverified'


@needs_node
@pytest.mark.parametrize(('quote', 'start'), [('"', 'abc'), ("'", 'abc'), ('"', "'abc'")])
def test_text_after_the_closing_quote_goes_with_the_value(tmp_path, quote, start):
    # node takes line 3 into K. Left in the file, it would become the last definition of Q.
    text = f'Q=good\nK={quote}{start}\nQ=evil{quote}tail\nZ=1\n'
    entry, = suggestions(write(tmp_path, text), *PY_NODE, '--want', 'node', '--show-values')['keys']
    assert (entry['key'], entry['line'], entry['status']) == ('K', 2, 'verified')
    assert 'replace lines 2-3' in entry['text']
    fixed = write(tmp_path, f"Q=good\n{entry['replacement']}\nZ=1\n", 'fixed.env')
    for name in ('python-dotenv', 'node'):
        assert parse(name, fixed)['values'] == {'Q': 'good', 'K': f'{start}\nQ=evil', 'Z': '1'}


@needs_node
def test_a_reading_of_one_line_replaces_only_that_line(tmp_path):
    # node reads the backticks over two lines; python-dotenv reads K, and then Q.
    path = write(tmp_path, 'K=`abc\nQ=evil`\n')
    entry = suggestions(path, *PY_NODE, '--want', 'python-dotenv', '--show-values')['keys'][0]
    assert (entry['key'], entry['status'], entry['replacement']) == ('K', 'verified', "K='`abc'")
    assert 'replace lines' not in entry['text']


def test_kubectl_changes_keep_the_text_after_a_closing_quote_with_the_value(tmp_path):
    need('node', 'kubectl')
    path = write(tmp_path, 'Q=good\nK="abc\nQ=evil"tail\n')
    report = suggestions(path, '--libs', 'python-dotenv,node,kubectl')
    assert [(change['line'], change['end_line']) for change in report['file_changes']] == [(2, 3)]
    assert 'one line' in report['file_changes'][0]['reason']
    assert [entry['key'] for entry in report['keys']] == ['K']


@pytest.mark.parametrize(('text', 'names', 'want', 'statuses'), [
    # The value of K ends on its third line, after an escaped quote. A line left over from it redefines Q.
    ("Q=1\nPASS=abc#123\nK='a\nb\\'c\nQ=d'\nLAST=x#y\n", 'python-dotenv,dotenv', 'python-dotenv',
     {'PASS': 'verified', 'K': 'unverified', 'LAST': 'verified'}),
    # It adds R, which the wanted reading does not have.
    ("K='a\nb\\'c\nR=`d#'\n", 'python-dotenv,node', 'python-dotenv', {'K': 'unverified', 'R': 'no_value'}),
    # No reading of Q is the right one yet, so all of them have to stay. (compose reads Q:x=2 as Q.)
    ("Q=1\nQ:x=2\nK='a\nb\\'c\nQ=d'\n", 'python-dotenv,node,compose', None,
     {'Q': 'choose', 'Q:x': 'no_spelling', 'K': 'unverified'}),
    # npm dotenv reads K on one line and then Q, which has no spelling of its own to put back.
    ("K=\"a\\nb\nQ='a\"x#\\'d'\n", 'node,dotenv', 'dotenv', {'K': 'unverified', 'Q': 'no_spelling'}),
])
def test_a_spelling_that_changes_another_key_is_not_suggested(tmp_path, text, names, want, statuses):
    need(*names.split(','))
    report = suggestions(write(tmp_path, text), '--libs', names, *(('--want', want) if want else ()))
    assert {entry['key']: entry['status'] for entry in report['keys']} == statuses


def test_mixed_line_endings_are_not_taken_for_a_changed_key(tmp_path):
    # The whole file is checked with CRLF, and compose keeps the CR inside Q.
    need('node', 'compose')
    path = write(tmp_path, 'Q="a\nb"\r\nPASS=abc#123\r\n')
    entry, = suggestions(path, '--libs', 'python-dotenv,node,compose')['keys']
    assert (entry['key'], entry['status']) == ('PASS', 'verified')


def test_demo_with_every_parser():
    need('python-dotenv', 'node', 'dotenv', 'compose', 'kubectl')
    before = (FIXTURES / 'demo.env').read_bytes()
    entries = {entry['key']: entry for entry in suggestions(FIXTURES / 'demo.env')['keys']}
    assert (FIXTURES / 'demo.env').read_bytes() == before
    assert {key: entry['status'] for key, entry in entries.items()} == {
        'APP_NAME': 'verified', 'DATABASE_URL': 'no_spelling', 'SESSION_KEY': 'no_spelling',
        'LOG_DIR': 'no_spelling', 'GREETING': 'verified', 'API_TOKEN': 'verified'}
    assert entries['DATABASE_URL']['best']['parsers'] == ['python-dotenv', 'node', 'dotenv', 'compose']
    assert entries['DATABASE_URL']['best']['spelling'] == 'single_quotes'
