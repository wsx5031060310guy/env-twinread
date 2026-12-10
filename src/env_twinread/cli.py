"""Command line interface for env-twinread."""

import argparse
import json
from pathlib import Path

from . import __version__
from .compare import PARSERS, UNDEFINED, compare
from .parsers import parse


DESCRIPTIONS = {
    'absent': 'key not defined',
    'extra': 'key defined only here',
    'no_value': 'key has no value',
    'has_value': 'has a value where others have none',
    'quotes_kept': 'surrounding quotes kept in the value',
    'cut_at_hash': "value stops at '#'",
    'comment_kept': "text after ' #' kept in the value",
    'whitespace': 'leading/trailing spaces differ',
    'not_expanded': '${VAR} not expanded',
    'expanded': '${VAR} expanded',
    'dollar_escape': "'$$' read differently",
    'backticks': 'backticks handled differently',
    'backslashes': 'backslash escapes handled differently',
    'other': 'different value',
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(3, f'{self.prog}: error: {message}\n')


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
    args_parser = Parser(prog='env-twinread')
    args_parser.add_argument('file')
    args_parser.add_argument('--json', action='store_true')
    args_parser.add_argument('--show-values', action='store_true')
    args_parser.add_argument('--parsers')
    args = args_parser.parse_args(argv)
    names = PARSERS
    if args.parsers is not None:
        requested = args.parsers.split(',')
        if not requested or any(name not in PARSERS for name in requested):
            args_parser.error('unknown parser in --parsers')
        names = tuple(name for name in PARSERS if name in requested)
    path = Path(args.file)
    if not path.is_file():
        args_parser.error(f'not a file: {args.file}')
    absolute = path.resolve()
    readings = {name: parse(name, absolute) for name in names}
    rows, total = compare(readings, path.read_text(encoding='utf-8', errors='replace'))
    ok_count = sum(result['status'] == 'ok' for result in readings.values())
    exit_code = (2 if ok_count < 2 else
                 1 if rows or any(result['status'] == 'error' for result in readings.values()) else 0)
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
        public_rows = []
        for row in rows:
            groups = []
            for group in row['groups']:
                entry = {key: group[key] for key in ('label', 'parsers', 'kind')}
                if args.show_values:
                    entry['value'] = _visible_value(group['value'])
                groups.append(entry)
            public_rows.append({'key': row['key'], 'line': row['line'], 'groups': groups})
        print(json.dumps({'tool': 'env-twinread', 'version': __version__, 'file': args.file,
                          'parsers': public_parsers, 'keys': public_rows,
                          'summary': {'keys': total, 'differ': len(rows), 'exit_code': exit_code}},
                         ensure_ascii=False))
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
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
