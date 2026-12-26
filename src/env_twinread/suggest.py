"""Find one spelling per differing key that the chosen parsers all read the same.

Every spelling is read back with the real parsers before it is suggested. The
user's file is never changed, and results carry no values unless asked to.
"""

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import tempfile

from .compare import REFERENCE, UNDEFINED, _assignment, compare
from .parsers import parse

# Simplest first.
SPELLINGS = {
    'unquoted': 'write only the value, without quotes, comments or extra spaces',
    'single_quotes': 'wrap the value in single quotes',
    'double_quotes': 'wrap the value in double quotes',
    'double_quotes_escaped': ('wrap the value in double quotes on one line, writing \\" for ", '
                              '\\\\ for \\ and \\n for a line break'),
}
ENVIRONMENT_NOTE = ('not guaranteed: the value depends on environment variables '
                    '(such as ${VAR}), so the result can change')
# These comment lines end a quote that a bad spelling left open, so that it
# cannot swallow the next key in the same temporary file.
FENCE = ('#"', "#'", '#`')
# How parse() reports a timeout: Python's message, which starts with the command it
# ran. Anything else, whatever its wording, is the parser's own error.
TIMED_OUT = re.compile(r"Command '\['(?:node|docker|kubectl)', ")
# The part that every name for the key of one line shares: python-dotenv unquotes 'KEY',
# compose ends a key at ':', npm dotenv skips a BOM, and node can keep 'export' in the key.
BASE_KEY = re.compile(r"(?:[\s\ufeff':]|export\s)*([^\s\ufeff':]*)")
KUBECTL_KEY = re.compile(r'(?!\.\.|\.$)[-._a-zA-Z][-._a-zA-Z0-9]*')
CLOSING = {'"': re.compile(r'(?:\\.|[^"\\])*".*'), "'": re.compile(r"[^']*'.*"),
           '`': re.compile(r'[^`]*`.*')}


class _Stopped(Exception):
    """Nothing more can be verified. The message is safe to print."""


def _spell(spelling, value, newline):
    """Return value in this spelling, or None if it has no such form of its own."""
    if spelling == 'unquoted':
        return None if '\n' in value or '\r' in value else value
    raw = value.replace('\n', newline)
    if spelling == 'single_quotes':
        return f"'{raw}'"
    if spelling == 'double_quotes':
        return f'"{raw}"'
    escaped = value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r')
    return f'"{escaped}"' if escaped != raw else None


@contextmanager
def _private_directory():
    """A directory only the user can open, removed on success, failure or a signal."""
    def stop(signum, frame):
        raise SystemExit(128 + signum)

    previous = {}
    directory = None
    try:
        for name in ('SIGTERM', 'SIGHUP'):
            try:
                number = getattr(signal, name)
                if signal.getsignal(number) == signal.SIG_DFL:
                    previous[number] = signal.signal(number, stop)
            except (AttributeError, ValueError):  # not on this platform, or not the main thread
                pass
        directory = tempfile.mkdtemp(prefix='env-twinread-')
        yield Path(directory)
    finally:
        # A second Ctrl-C must not stop the cleanup.
        for number in (signal.SIGINT, *previous):
            try:
                previous.setdefault(number, signal.getsignal(number))
                signal.signal(number, signal.SIG_IGN)
            except ValueError:
                previous.pop(number, None)
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)
            if os.path.exists(directory):
                print(f'env-twinread: warning: could not remove {directory}; '
                      'it can contain values, delete it yourself', file=sys.stderr)
        for number, handler in previous.items():
            signal.signal(number, handler if handler is not None else signal.SIG_DFL)


class _Reader:
    """Runs the real parsers on temporary text."""

    def __init__(self, directory, source, readings):
        self.directory = directory
        self.versions = {name: result.get('version') for name, result in readings.items()}
        # npm dotenv is looked up from the file's directory: use the project's copy here too.
        for parent in source.parents:
            package = parent / 'node_modules' / 'dotenv'
            if (package / 'package.json').is_file():
                try:
                    (directory / 'node_modules').mkdir()
                    (directory / 'node_modules' / 'dotenv').symlink_to(package, target_is_directory=True)
                except OSError:
                    pass  # The version check in read() still catches a different copy.
                break

    def read(self, name, text):
        """Return the values name reads from text, or None if it rejects the file."""
        path = self.directory / 'candidate.env'
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        # python-dotenv logs line numbers of the temporary file, which mean nothing to the user.
        logger = logging.getLogger('dotenv.main')
        disabled, logger.disabled = logger.disabled, True
        try:
            with os.fdopen(descriptor, 'w', encoding='utf-8', newline='') as target:
                target.write(text)
            result = parse(name, path)
        finally:
            logger.disabled = disabled
            path.unlink()
        if result['status'] == 'error' and not TIMED_OUT.match(result['raw_error']):
            return None
        if result['status'] != 'ok':  # a timeout, or the parser is gone
            raise _Stopped(f'{name} stopped responding while the spellings were checked')
        if result.get('version') != self.versions[name]:
            raise _Stopped(f'a different {name} version was found while the spellings were checked')
        return result['values']

    def read_entries(self, name, entries, newline):
        """Read (key, line) entries from one file and return a value for each."""
        def split(part):
            text = newline.join(line for _, entry in part for line in (entry, *FENCE)) + newline
            values = self.read(name, text)
            if values is not None:
                return [values.get(key, UNDEFINED) for key, _ in part]
            if len(part) == len(entries) and self.read(name, 'A=1\n') != {'A': '1'}:
                raise _Stopped(f'{name} failed while the spellings were checked')
            if len(part) == 1:
                return [UNDEFINED]
            middle = len(part) // 2
            return split(part[:middle]) + split(part[middle:])
        return split(entries)


def _definitions(lines, readings):
    """Return (first, last, key) line indexes of each definition, in file order."""
    multiline = {key for result in readings.values() if result['status'] == 'ok'
                 for key, value in result['values'].items() if value and '\n' in value}
    found = []
    index = 0
    while index < len(lines):
        assignment = _assignment(lines[index].removesuffix('\r'))
        last = index
        if assignment is not None:
            key, value, _ = assignment
            closing = CLOSING.get(value[:1])
            if key in multiline and closing and not closing.fullmatch(value[1:]):
                for number in range(index + 1, len(lines)):
                    if closing.fullmatch(lines[number].removesuffix('\r')):
                        last = number  # text after the quote is lost with this line, not read as a key
                        break
            found.append((index, last, key))
        index = last + 1
    return found


def _for_kubectl(lines, definitions):
    """Return lines kubectl should accept, the changes made, and keys it cannot read."""
    lines = list(lines)
    changes = []
    dropped = set()
    last_line = {}

    def change(first, last, reason):
        changes.append({'line': first + 1, 'end_line': last + 1, 'reason': reason,
                        'parsers': ['kubectl']})

    def define(key, first, last):
        if key in last_line:
            old_first, old_last = last_line[key]
            lines[old_first:old_last + 1] = [''] * (old_last + 1 - old_first)
            changes[:] = [entry for entry in changes if entry['line'] != old_first + 1]
            change(old_first, old_last, f'remove it; line {first + 1} defines the same key again '
                                        'and kubectl rejects duplicates')
        last_line[key] = first, last

    ends = {first: (last, key) for first, last, key in definitions}
    index = 0
    while index < len(lines):
        last, name = ends.get(index, (index, None))
        if last > index:
            define(name, index, last)
            change(index, last, 'put the value on one line; kubectl reads every line as a separate key')
            lines[index:last + 1] = [''] * (last + 1 - index)
            dropped.add(name)
            index = last + 1
            continue
        raw = lines[index].removesuffix('\r').lstrip()
        key = raw.split('=', 1)[0]
        if raw and not raw.startswith('#'):
            if not KUBECTL_KEY.fullmatch(key):
                assignment = _assignment(raw)
                reasons = []
                if assignment and KUBECTL_KEY.fullmatch(assignment[0]):
                    key, value, _ = assignment
                    rest = re.sub(r'^export[ \t]+', '', raw)
                    if rest != raw:
                        reasons.append("remove 'export'")
                    if rest[len(key):].lstrip(' \t').startswith(':'):
                        reasons.append("write '=' instead of ':' after the key")
                    elif rest[len(key):len(key) + 1] in (' ', '\t'):
                        reasons.append("remove the spaces around '='")
                    lines[index] = f'{key}={value}'
                else:
                    reasons.append('rename the key or remove the line; kubectl does not accept this key name')
                    lines[index] = key = ''
                change(index, index, ' and '.join(reasons))
            if key:
                define(key, index, index)
                dropped.discard(key)
        index += 1
    return lines, sorted(changes, key=lambda entry: entry['line']), dropped


class _Search:
    def __init__(self, reader, names, lines, separator, newline):
        self.reader, self.names, self.lines = reader, names, lines
        self.separator, self.newline = separator, newline
        self.before = {}  # what each parser reads from the file without any spelling
        self.kept = {}  # for a key they read differently: the parsers whose reading must stay, by option

    def solve(self, items):
        """Add 'spelling', 'written' and 'parsers' of the best spelling to each item."""
        for item in items:
            item.update(spelling=None, written=None, parsers=[])
        for spelling in SPELLINGS:
            files = []
            for item in items:
                if len(item['parsers']) == len(self.names):
                    continue
                value = _spell(spelling, item['target'], self.newline)
                # kubectl would reject the whole file over a value that spans lines.
                if value is None or ('kubectl' in self.names and self.newline in value):
                    continue
                # One file cannot hold two lines that a parser may read as the same key.
                place = next((file for file in files
                              if all(other['base'] != item['base'] for _, _, other in file)), None)
                if place is None:
                    files.append(place := [])
                place.append((item['key'], f"{item['prefix']}{item['key']}={value}", item))
            for file in files:
                agree = [[] for _ in file]
                for name in self.names:
                    values = self.reader.read_entries(name, [entry[:2] for entry in file], self.newline)
                    for names, value, (_, _, item) in zip(agree, values, file):
                        if value == item['target']:
                            names.append(name)
                for names, (_, line, item) in zip(agree, file):
                    if len(names) > len(item['parsers']):
                        item.update(spelling=spelling, written=line, parsers=names)
        for item in items:
            # An opening quote that never closes can still work, unless a later line closes it.
            # The fence always closes it, so try this last resort without one.
            if len(item['parsers']) < len(self.names) and item['target'][:1] in tuple('"\'`'):
                value = _spell('unquoted', item['target'], self.newline)
                line = f"{item['prefix']}{item['key']}={value}"
                if value is not None and all(
                        (self.reader.read(name, line + self.newline) or {}).get(item['key']) == item['target']
                        for name in self.names):
                    item.update(spelling='unquoted', written=line, parsers=list(self.names))

    def read_file(self, items):
        """Return what each parser reads from the whole file with these spellings in place."""
        lines = list(self.lines)
        for item in items:
            first, last = item['place']
            lines[first:last + 1] = [item['written']] + [''] * (last - first)
        if self.newline == '\r\n':
            lines = [line.removesuffix('\r') + '\r' for line in lines[:-1]] + lines[-1:]
        text = self.separator.join(lines)
        return {name: self.reader.read(name, text) or {} for name in self.names}

    def changes_others(self, after, items, option):
        """Whether a key other than those of items is not read as before."""
        own = {item['key'] for item in items}
        for name in self.names:
            if not all(name in item['parsers'] for item in items):
                continue  # A partial spelling promises nothing for this parser.
            before = self.before[name]
            for key in {**before, **after[name]}:
                if (key not in own and before.get(key, UNDEFINED) != after[name].get(key, UNDEFINED)
                        and (key not in self.kept or name in self.kept[key].get(option, self.kept[key][None]))):
                    return True
        return False

    def check_in_file(self, items, option=None):
        """Read the whole file with these spellings in place; mark items that fail there.

        Items marked before are left out. Return whether any more were marked.
        """
        items = [item for item in items if item['written'] is not None and not item.get('fails_in_file')]
        if not items:
            return False
        after = self.read_file(items)
        failed = [item for item in items if any(after[name].get(item['key'], UNDEFINED) != item['target']
                                                for name in item['parsers'])]
        if not failed and self.changes_others(after, items, option):
            # Blame one spelling: with those before it in place nothing else changes, with it something does.
            good, bad = 0, len(items)
            while bad - good > 1:
                middle = (good + bad) // 2
                if self.changes_others(self.read_file(items[:middle]), items, option):
                    bad = middle
                else:
                    good = middle
            failed = [items[good]]
        for item in failed:
            item['fails_in_file'] = True
        return bool(failed)


def _depends_on_environment(item, row, names):
    """Whether a reading of this key can change with the environment."""
    texts = [item['source'], *(group['value'] for group in row['groups'] if isinstance(group['value'], str))]
    if any(re.search(r'\$\{[^}]*\}', text) for text in texts):
        return True
    if '=' not in item['source'] and ':' not in item['source']:
        # compose and kubectl read a bare KEY from the environment.
        return bool({'compose', 'kubectl'} & set(names))
    # Only compose expands $NAME; a reading that still has it was not expanded.
    return 'compose' in names and any(reference not in item['target']
                                      for reference in REFERENCE.findall(item['source']))


def _written_value(source):
    """Return the value as the file spells it, without its quotes."""
    source = source.replace('\r\n', '\n').removesuffix('\r')
    assignment = _assignment(source)
    text = assignment[1].strip() if assignment else ''
    return text[1:-1] if len(text) > 1 and text[0] == text[-1] and text[0] in '"\'`' else text


def _spelling_result(item, show_values):
    """Describe how to write the item, without its value unless asked."""
    text = SPELLINGS[item['spelling']]
    if item['target'] == '':
        text = "write nothing after '='" if item['spelling'] == 'unquoted' else text
    elif item['target'] != _written_value(item['source']):
        text += f" (use the value as {item['read_by']} reads it now; the file spells it differently)"
    if not re.match(r'[ \t]*(?:export[ \t]+)?[^:=\s]+[ \t]*=', item['source']):
        text += "; use '=' after the key"
    first, last = item['place']
    if last > first:
        text += f'; replace lines {first + 1}-{last + 1}'
    result = {'spelling': item['spelling'], 'text': text, 'parsers': item['parsers']}
    if show_values:
        result['replacement'] = item['written']
    return result


def _item_result(item, names, show_values):
    if item.get('fails_in_file'):
        return {'status': 'unverified'}
    if len(item['parsers']) == len(names):
        status = 'depends_on_environment' if item['environment'] else 'verified'
        return {'status': status, **_spelling_result(item, show_values)}
    best = _spelling_result(item, show_values) if item['spelling'] else None
    return {'status': 'no_spelling', 'tried': list(names), 'best': best,
            'depends_on_environment': item['environment']}


def _suggest(reader, readings, content, want, show_values, report):
    names = [name for name, result in readings.items() if result['status'] == 'ok']
    report['not_covered'] = {name: 'it could not read the file' for name, result in readings.items()
                             if result['status'] == 'error'}
    if (content.startswith('\ufeff') and 'node' in names
            and any(key.startswith('\ufeff') for key in readings['node']['values'])):
        content = content[1:]
        report['file_changes'].append({
            'line': 1, 'end_line': 1, 'parsers': ['node'],
            'reason': 'remove the byte order mark (BOM) before it; node reads it as part of the first key'})
        for name in names:
            values = reader.read(name, content)
            if values is None:
                raise _Stopped(f'{name} cannot read the file without its byte order mark')
            readings[name] = {**readings[name], 'values': values}
    separator = '\n' if '\n' in content else '\r'
    newline = '\r\n' if '\r\n' in content else '\n'
    lines = content.split(separator)
    definitions = _definitions(lines, readings)
    unread = set()
    if readings.get('kubectl', {'status': 'skipped'})['status'] != 'skipped':
        fixed, changes, dropped = _for_kubectl(lines, definitions)
        if changes:
            report['file_changes'] += changes
            values = reader.read('kubectl', separator.join(fixed))
            if values is None:
                names = [name for name in names if name != 'kubectl']
                report['not_covered']['kubectl'] = 'it cannot read the file even after the changes above'
            else:
                readings['kubectl'] = {**readings['kubectl'], 'status': 'ok', 'values': values}
                report['not_covered'].pop('kubectl', None)
                names = [name for name in readings if name in names or name == 'kubectl']
                lines, unread = fixed, dropped
    report['parsers'] = names
    if want and want not in names:
        report['reason'] = f'{want} could not read the file'
        return
    if len(names) < 2:
        report.update(status='not_compared', reason='fewer than 2 parsers can be compared')
        return
    rows, _ = compare({name: readings[name] for name in names}, content)
    places = {key: (first, last) for first, last, key in definitions}
    source_lines = content.split(separator)
    fixed_items, chosen = [], {}
    pending = []
    kept = {}
    for row in rows:
        key = row['key']
        groups = row['groups']
        if key in unread:  # kubectl has no reading of its own to count
            groups = [{**group, 'parsers': [name for name in group['parsers'] if name != 'kubectl']}
                      for group in groups]
            groups = sorted((group for group in groups if group['parsers']),
                            key=lambda group: -len(group['parsers']))
        tie = len(groups) > 1 and len(groups[0]['parsers']) == len(groups[1]['parsers'])
        alike = {name: group['parsers'] for group in groups for name in group['parsers']}
        kept[key] = {None: alike.get(want, ()) if want else names if tie else groups[0]['parsers']}
        place = places.get(key) or places.get(key.lstrip('\ufeff'))
        if place is None and row['line'] is not None:
            place = row['line'] - 1, row['line'] - 1
        entry = {'key': key, 'line': place[0] + 1 if place else None}
        report['keys'].append(entry)
        if place is None:
            entry.update(status='no_line')
            continue
        if 'kubectl' in names and not KUBECTL_KEY.fullmatch(key):
            entry.update(status='bad_key')
            continue

        def make(group):
            first, last = place
            if '\n' not in group['value']:
                last = first  # Only other parsers read on to the closing quote.
            source = '\n'.join(source_lines[first:last + 1])
            exported = re.match(r'[ \t]*export[ \t]', source) and 'kubectl' not in names
            item = {'key': key, 'base': BASE_KEY.match(key).group(1), 'place': (first, last), 'source': source,
                    'target': group['value'], 'read_by': want or group['parsers'][0],
                    'prefix': 'export ' if exported else ''}
            item['environment'] = _depends_on_environment(item, row, names)
            return item

        if want:
            group = next((group for group in groups if want in group['parsers']), None)
            if group is None or not isinstance(group['value'], str):
                entry.update(status='no_value', want=want)
                continue
        else:
            group = groups[0]
            if tie or not isinstance(group['value'], str):
                entry.update(status='choose', reason='tie' if tie else 'no_value', options=[])
                kept[key].update(alike)
                for option in groups:
                    if isinstance(option['value'], str):
                        item = make(option)
                        chosen.setdefault(option['parsers'][0], []).append(item)
                        pending.append((entry, option['parsers'][0], item))
                continue
        item = make(group)
        fixed_items.append(item)
        pending.append((entry, None, item))
    search = _Search(reader, names, lines, separator, newline)
    search.solve([item for _, _, item in pending])
    search.kept = kept
    search.before = ({name: readings[name]['values'] for name in names}
                     if separator.join(lines) == content and newline == '\n' else search.read_file([]))
    together = []
    for option, items in {None: [], **chosen}.items():
        # An option replaces its line, so a suggestion for that same line does not apply with it.
        taken = {item['place'][0] for item in items}
        items = [item for item in fixed_items if item['place'][0] not in taken] + items
        # The verified ones have to work without the partial ones too.
        complete = [item for item in items if len(item['parsers']) == len(names)]
        together += [(complete, option)] if len(complete) == len(items) else [(complete, option), (items, option)]
    # The others may have passed only because of a line that is now left out: start over without it.
    while any(search.check_in_file(items, option) for items, option in together):
        pass
    for entry, option, item in pending:
        result = _item_result(item, names, show_values)
        if option is None:
            entry.update(result)
        else:
            entry['options'].append({'want': option, **result})
    report['status'] = 'ok' if report['keys'] or report['file_changes'] else 'nothing_to_change'


def suggest(path, readings, content, want=None, show_values=False):
    """Return a report of verified spellings for the keys that readings disagree on."""
    report = {'status': 'failed', 'want': want, 'parsers': [], 'not_covered': {},
              'file_changes': [], 'keys': []}
    if '\ufffd' in content:
        try:
            raw = path.read_bytes()
            raw.decode('utf-8')
        except UnicodeDecodeError as exc:
            report['reason'] = (f"line {raw[:exc.start].count(10) + 1} is not valid UTF-8; "
                                'save the file as UTF-8 first')
            return report
        except OSError:
            report['reason'] = 'the file could not be read again'
            return report
    try:
        with _private_directory() as directory:
            _suggest(_Reader(directory, path, readings), dict(readings), content, want, show_values, report)
    except (_Stopped, OSError, UnicodeError) as exc:
        reason = str(exc) if isinstance(exc, _Stopped) else 'the temporary file could not be written or read'
        report.update(status='failed', reason=reason, keys=[])
    return report


def _pasteable(line):
    """Whether printing line to this terminal keeps it intact and harmless."""
    try:
        line.encode(getattr(sys.stdout, 'encoding', None) or 'utf-8')
    except UnicodeEncodeError:
        return False
    return all(char.isprintable() or char in '\n\t' for char in line.replace('\r\n', '\n'))


def _text_result(result, names, prefix):
    """Return the text lines for one key or one --want option."""
    if result['status'] == 'unverified':
        return [f'{prefix}no verified spelling: what works on its own does not work in this file; '
                'fix the other lines first, then run again']
    replacement = None
    if result['status'] == 'no_spelling':
        output = [f"{prefix}no spelling works for all of: {', '.join(names)}"]
        best = result['best']
        if best:
            output.append(f"  at most: {', '.join(best['parsers'])}  -- {best['text']}")
            replacement = best.get('replacement')
        if result['depends_on_environment']:
            output.append(f'  {ENVIRONMENT_NOTE}')
    else:
        ending = (f"verified with {', '.join(result['parsers'])}" if result['status'] == 'verified' else
                  f"read alike here by {', '.join(result['parsers'])}; {ENVIRONMENT_NOTE}")
        output = [f"{prefix}{result['text']}  -- {ending}"]
        replacement = result.get('replacement')
    if replacement is not None:
        output.append(replacement if _pasteable(replacement) else
                      '  (the line has characters that cannot be printed here; use --json)')
    return output


def text_lines(report, show_values=False):
    """Return the report as lines of text."""
    if report['status'] == 'nothing_to_change':
        output = [f"Suggestions: nothing to change for {', '.join(report['parsers'])}."]
    else:
        output = ['Suggestions (your file was not changed'
                  + ('; contains values, use locally):' if show_values else '):')]
    if report['file_changes']:
        output.append('Change these lines first:')
        for change in report['file_changes']:
            lines = (f"line {change['line']}" if change['line'] == change['end_line'] else
                     f"lines {change['line']}-{change['end_line']}")
            output.append(f"  {lines}: {change['reason']}  (for {', '.join(change['parsers'])})")
    for name, reason in report['not_covered'].items():
        output.append(f'Not covered: {name}, because {reason}.')
    if 'reason' in report:
        output.append(f"No suggestion: {report['reason']}.")
    for entry in report['keys']:
        key = entry['key'] if entry['key'].isprintable() else repr(entry['key'])
        prefix = f"{key}  (line {entry['line'] or '?'})  "
        if entry['status'] == 'choose':
            why = ('no reading has the most parsers' if entry['reason'] == 'tie' else
                   'most parsers read no value')
            names = [option['want'] for option in entry['options']]
            output.append(f'{prefix}{why}; choose the right one with --want'
                          + ('' if names else ', but no parser reads a value here'))
            for option in entry['options']:
                output += _text_result(option, report['parsers'], f"  --want {option['want']}: ")
        elif entry['status'] == 'no_value':
            output.append(f"{prefix}{entry['want']} reads no value here; choose another parser with --want")
        elif entry['status'] == 'bad_key':
            output.append(f'{prefix}kubectl does not accept this key name; rename it first')
        elif entry['status'] == 'no_line':
            output.append(f'{prefix}no suggestion: the line that defines it was not found')
        else:
            output += _text_result(entry, report['parsers'], prefix)
    return output
