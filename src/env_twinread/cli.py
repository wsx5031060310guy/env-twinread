"""Command line interface for env-twinread."""

import argparse
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys

from . import __version__
from .compare import PARSERS, UNDEFINED, compare


DESCRIPTIONS = {
    'absent': 'key not defined',
    'extra': 'key defined only here',
    'no_value': 'key has no value',
    'has_value': 'has a value where others have none',
    'quotes_kept': 'surrounding quotes kept in the value',
    'cut_at_hash': "value stops at '#'",
    'comment_kept': "text after ' #' kept in the value",
    'whitespace': 'leading/trailing spaces differ',
    'line_endings': 'CRLF and LF line endings differ',
    'not_expanded': '${VAR} not expanded',
    'expanded': '${VAR} expanded',
    'dollar_escape': "'$$' read differently",
    'backticks': 'backticks handled differently',
    'backslashes': 'backslash escapes handled differently',
    'other': 'different value',
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.fail(message)

    def fail(self, message):
        self.exit(3, f'{self.prog}: error: {message}\n')


def _install_js():
    if not shutil.which('npm'):
        return 'npm not found'
    cache = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'env-twinread' / 'node'
    try:
        cache.mkdir(parents=True, exist_ok=True)
        command = ['npm', 'install', '--no-save', '--no-package-lock', '--no-audit',
                   '--no-fund', 'dotenv@18.0.10']
        print('Installing npm dotenv in ' + str(cache), file=sys.stderr)
        result = subprocess.run(command, cwd=cache, capture_output=True, text=True,
                                encoding='utf-8', timeout=120, check=False)
        if result.stdout:
            print(result.stdout, end='', file=sys.stderr)
        if result.stderr:
            print(result.stderr, end='', file=sys.stderr)
        if result.returncode:
            return f'npm exited with status {result.returncode}'
        try:
            package = json.loads((cache / 'node_modules' / 'dotenv' / 'package.json').read_text())
            if package.get('version') != '18.0.10':
                return 'npm did not install dotenv 18.0.10 in the cache'
        except (OSError, ValueError):
            return 'npm did not install dotenv 18.0.10 in the cache'
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return None


def _visible_value(value):
    if value is UNDEFINED:
        return {'undefined': True}
    return value


def _text_value(value):
    if value is UNDEFINED:
        return '(not defined)'
    if value is None:
        return '(no value)'
    return repr(value)


def _parser_display(name, result, show_values):
    if result['status'] == 'skipped':
        return f"{name} ({result['reason']})"
    if result['status'] == 'error':
        return f"{name} ({result.get('raw_error', result['error']) if show_values else result['error']})"
    return f"{name} {result['version']}"


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    args_parser = Parser(
        prog='env-twinread',
        description='Compare how .env parsers read the same file.',
        epilog=('Exit codes:\n'
                '  0  At least two parsers ran and read every key the same way\n'
                '  1  Some keys differ, or a parser could not read the file at all\n'
                '  2  Fewer than two parsers could run, so nothing was compared\n'
                '  3  File not found, unreadable, bad arguments, missing required '
                'Python dependency, or --install-js failure'),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    args_parser.add_argument('file', nargs='?', metavar='PATH', help='path to the .env file to compare')
    args_parser.add_argument('--json', action='store_true', help='print a machine-readable report')
    args_parser.add_argument('--show-values', action='store_true',
                             help='include values and raw parser errors (use locally)')
    args_parser.add_argument('--libs', dest='libs', metavar='LIST',
                             help='comma-separated parsers: ' + ', '.join(PARSERS))
    args_parser.add_argument('--parsers', dest='libs', metavar='LIST',
                             help='alias for --libs (same comma-separated parser names)')
    args_parser.add_argument('--suggest', action='store_true',
                             help='for each differing key, find a spelling the parsers all read the same')
    args_parser.add_argument('--want', metavar='NAME',
                             help='with --suggest: use what this parser reads as the right value')
    args_parser.add_argument('--install-js', action='store_true',
                             help='install npm dotenv in the user cache, then compare if PATH is given')
    args_parser.add_argument('--version', action='version', version=f'env-twinread {__version__}',
                             help='print version and exit')
    args = args_parser.parse_args(argv)
    if args.file is None and not args.install_js:
        args_parser.error('the following arguments are required: PATH')
    names = PARSERS
    if args.libs is not None:
        requested = args.libs.split(',')
        if any(not name.strip() for name in requested):
            args_parser.fail('--libs is empty')
        unknown = next((name for name in requested if name not in PARSERS), None)
        if unknown is not None:
            args_parser.fail(f'unknown parser in --libs: {unknown} (known: {", ".join(PARSERS)})')
        names = tuple(name for name in PARSERS if name in requested)
    if args.want is not None:
        if not args.suggest:
            args_parser.fail('--want needs --suggest')
        if args.want not in PARSERS:
            args_parser.fail(f'unknown parser in --want: {args.want} (known: {", ".join(PARSERS)})')
        if args.want not in names:
            args_parser.fail(f'--want {args.want} is not in --libs')
    if args.suggest and args.file is None:
        args_parser.fail('--suggest needs PATH')
    if args.file is not None:
        path = Path(args.file)
        try:
            if path.is_dir():
                raise IsADirectoryError(f'{args.file} is a directory')
            with path.open(encoding='utf-8', errors='replace', newline='') as source:
                content = source.read()
        except OSError as exc:
            args_parser.fail(f'cannot read {args.file}: {exc.strerror or exc}')
    if args.install_js:
        failure = _install_js()
        if failure:
            args_parser.fail(f'--install-js failed: {failure}')
        if args.file is None:
            return 0
    absolute = path.resolve()
    try:
        from .parsers import parse
    except ImportError:
        args_parser.fail('python-dotenv is not installed')
    readings = {name: parse(name, absolute) for name in names}
    if args.want is not None and readings[args.want]['status'] == 'skipped':
        args_parser.fail(f"--want {args.want} did not read the file: {readings[args.want]['reason']}")
    rows, total = compare(readings, content)
    ok_count = sum(result['status'] == 'ok' for result in readings.values())
    exit_code = (2 if ok_count < 2 else
                 1 if rows or any(result['status'] == 'error' for result in readings.values()) else 0)
    if args.suggest:
        from .suggest import suggest, text_lines
        suggestions = suggest(absolute, readings, content, args.want, args.show_values)
        # kubectl can take part once the lines it rejects are changed; other failures are final.
        if (args.want is not None and readings[args.want]['status'] == 'error'
                and args.want not in suggestions['parsers']):
            args_parser.fail(f'--want {args.want} did not read the file: it reported an error')
        # The "duplicate key" kubectl names can be a line of a multi-line value.
        failed = readings.get('kubectl', {})
        if failed.get('error', '').startswith('duplicate key ') and not any(
                failed['error'] == f'duplicate key {key}'
                for result in readings.values() if result['status'] == 'ok' for key in result['values']):
            readings['kubectl'] = {**failed, 'error': 'duplicate key'}
    if args.json:
        public_parsers = {}
        for name, result in readings.items():
            status = result['status']
            entry = {'status': status}
            if 'version' in result and result['version']:
                entry['version'] = result['version']
            if status == 'ok':
                entry['keys'] = len(result['values'])
            elif status == 'error':
                entry['error'] = result.get('raw_error', result['error']) if args.show_values else result['error']
            else:
                entry['reason'] = result['reason']
            public_parsers[name] = entry
        libraries = []
        for name, entry in public_parsers.items():
            library = {'name': name, 'status': entry['status'],
                       'version': entry.get('version'), 'reason': entry.get('reason')}
            for key in ('keys', 'error'):
                if key in entry:
                    library[key] = entry[key]
            libraries.append(library)
        public_rows = []
        for row in rows:
            groups = []
            for group in row['groups']:
                entry = {key: group[key] for key in ('label', 'parsers', 'kind')}
                entry['libraries'] = group['parsers']
                entry['kind_text'] = DESCRIPTIONS[group['kind']] if group['kind'] else None
                if args.show_values:
                    entry['value'] = _visible_value(group['value'])
                groups.append(entry)
            public_rows.append({'key': row['key'], 'line': row['line'], 'groups': groups})
        report = {'tool': 'env-twinread', 'version': __version__, 'file': args.file,
                  'parsers': public_parsers, 'libraries': libraries, 'keys': public_rows,
                  'summary': {'keys': total, 'differ': len(rows), 'exit_code': exit_code}}
        if args.suggest:
            report['suggestions'] = suggestions
        print(json.dumps(report, ensure_ascii=True))
    else:
        print(f'env-twinread {__version__}  {args.file}')
        read_by = [_parser_display(name, result, args.show_values)
                   for name, result in readings.items() if result['status'] == 'ok']
        skipped = [_parser_display(name, result, args.show_values)
                   for name, result in readings.items() if result['status'] == 'skipped']
        failed = [_parser_display(name, result, args.show_values)
                  for name, result in readings.items() if result['status'] == 'error']
        print('read by: ' + (', '.join(read_by) or 'none'))
        print('skipped: ' + (', '.join(skipped) or 'none'))
        print('failed: ' + (', '.join(failed) or 'none'))
        for row in rows:
            key = row['key'] if row['key'].isprintable() else repr(row['key'])
            line = row['line'] if row['line'] is not None else '?'
            print(f'\n{key}  (line {line})  {len(row["groups"])} different readings')
            for group in row['groups']:
                suffix = f'  -- {DESCRIPTIONS[group["kind"]]}' if group['kind'] else ''
                value = f'  = {_text_value(group["value"])}' if args.show_values else ''
                print(f'  {group["label"]}  {", ".join(group["parsers"])}{suffix}{value}')
        if ok_count < 2:
            print('\nFewer than 2 parsers could read the file; nothing was compared.')
        elif rows:
            print(f'\n{len(rows)} of {total} keys read differently.')
        else:
            print(f'\nAll {total} keys read the same.')
        if args.suggest:
            print('\n' + '\n'.join(text_lines(suggestions, args.show_values)))
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
