"""Group parser readings and explain differences."""

import re

PARSERS = ('python-dotenv', 'node', 'dotenv', 'compose', 'kubectl')
UNDEFINED = object()


def classify(a, x):
    if a is x or a == x:
        return None
    if x is UNDEFINED:
        return 'absent'
    if a is UNDEFINED:
        return 'extra'
    if x is None:
        return 'no_value'
    if a is None:
        return 'has_value'
    if (len(x) >= 2 and x[0] == x[-1] and x[0] in "\"'"
            and not (len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'")):
        return 'quotes_kept'
    if a.startswith(x) and a[len(x):].lstrip().startswith('#'):
        return 'cut_at_hash'
    if x.startswith(a) and x[len(a):].lstrip().startswith('#'):
        return 'comment_kept'
    # The other parser kept both the quotes and the comment after them.
    if any(x.startswith(quote + a + quote) and x[len(a) + 2:].lstrip().startswith('#')
           for quote in "\"'"):
        return 'comment_kept'
    if x.strip() == a.strip():
        return 'whitespace'
    if '$' in x and '$' not in a:
        return 'not_expanded'
    if '$' in a and '$' not in x:
        return 'expanded'
    if x.replace('$$', '$') == a or a.replace('$$', '$') == x:
        return 'dollar_escape'
    if x.strip('`') == a.strip('`'):
        return 'backticks'
    if x.replace('\\', '') == a.replace('\\', ''):
        return 'backslashes'
    return 'other'


def _line_numbers(content):
    """Index assignments, parser-specific key aliases, and raw lines in one scan."""
    numbers = {}
    raw_numbers = {}
    aliases = {'python-dotenv': {}, 'compose': {}}
    quote = None
    skipped = []
    ambiguous_quote = False
    # A CR-only file has physical lines even without any LF characters.
    separator = '\n' if '\n' in content else '\r'
    for number, line in enumerate(content.lstrip('\ufeff').split(separator), 1):
        for segment in line.split('\r'):
            raw = segment.lstrip(' \t')
            for candidate in (raw, re.sub(r'^export[ \t]+', '', raw, count=1)):
                key = candidate.split('=', 1)[0].rstrip(' \t')
                if key:
                    raw_numbers.setdefault(key, number)
        line = line.removesuffix('\r')
        if quote is not None:
            if _closes_quote(line, quote):
                # A separate quoted assignment may end a parser's earlier value.
                closing = _assignment(line) if ambiguous_quote else None
                if (closing is not None and closing[1].startswith(quote)
                        and _closes_quote(closing[1][1:], quote)):
                    for skipped_number, skipped_line in skipped:
                        assignment = _assignment(skipped_line)
                        if assignment is not None:
                            numbers.setdefault(assignment[0], skipped_number)
                quote = None
                skipped.clear()
            else:
                skipped.append((number, line))
            continue
        assignment = _assignment(line)
        if assignment is None:
            continue
        key, value = assignment
        numbers.setdefault(key, number)
        # compose ends a key at ':' even before '='; python-dotenv unquotes 'KEY'.
        alternate = re.match(r"'([^']+)'$|([^:]+):", key)
        if alternate:
            parser = 'python-dotenv' if alternate.group(1) else 'compose'
            aliases[parser].setdefault(alternate.group(1) or alternate.group(2), number)
        if value and value[0] in "\"'`" and not _closes_quote(value[1:], value[0]):
            quote = value[0]
            skipped = []
            ambiguous_quote = quote == '"' and re.search(r'\\"[ \t]*(#.*)?$', value)
    # With no closing quote, other parsers may treat the following lines as keys.
    if quote is not None:
        for number, line in skipped:
            assignment = _assignment(line)
            if assignment is not None:
                numbers.setdefault(assignment[0], number)
    return numbers, aliases, raw_numbers


def _find_line(index, key, parsers=PARSERS):
    """Locate a key, using only the aliases of the parsers that read it."""
    numbers, aliases, raw_numbers = index
    key = key.lstrip('\ufeff')
    if key in numbers:
        return numbers[key]
    lines = [aliases[name][key] for name in parsers if key in aliases.get(name, {})]
    return min(lines) if lines else raw_numbers.get(key)


def _assignment(line):
    line = line.lstrip(' \t')
    if not line or line.startswith('#'):
        return None
    line = re.sub(r'^export[ \t]+', '', line, count=1)
    equal = line.find('=')
    colon = re.match(r'^([^=:\s]+)[ \t]*:[ \t]*', line)
    colon_space = colon and any(char in ' \t' for char in line[colon.end(1):colon.end()])
    if colon and (equal < 0 or (colon.end() <= equal and colon_space)):
        key, value = colon.group(1), line[colon.end():].lstrip(' \t')
    elif equal >= 0:
        key, value = line[:equal].rstrip(' \t'), line[equal + 1:].lstrip(' \t')
    else:
        key, value = line.rstrip(' \t'), ''
    return (key, value) if key else None


def _closes_quote(value, quote):
    escaped = False
    for char in value:
        if char == quote and not escaped:
            return True
        # Single quotes in Node and npm dotenv do not use backslash escapes.
        if quote == '"' and char == '\\' and not escaped:
            escaped = True
        else:
            escaped = False
    return False


def line_number(content, key):
    return _find_line(_line_numbers(content), key)


def compare(readings, content):
    """Return differing rows and total key count."""
    names = [name for name in PARSERS if readings.get(name, {}).get('status') == 'ok']
    first_seen = {}
    for parser_index, name in enumerate(names):
        for key_index, key in enumerate(readings[name]['values']):
            first_seen.setdefault(key, (PARSERS.index(name), key_index))
    index = _line_numbers(content)
    lines = {key: _find_line(index, key, [name for name in names if key in readings[name]['values']])
             for key in first_seen}
    keys = sorted(first_seen, key=lambda key: (
        float('inf') if lines[key] is None else lines[key], first_seen[key]))
    rows = []
    for key in keys:
        groups = []
        for name in names:
            value = readings[name]['values'].get(key, UNDEFINED)
            for group in groups:
                if group['value'] is value or group['value'] == value:
                    group['parsers'].append(name)
                    break
            else:
                groups.append({'parsers': [name], 'value': value})
        if len(groups) == 1:
            continue
        groups.sort(key=lambda group: (-len(group['parsers']), PARSERS.index(group['parsers'][0])))
        rows.append({'key': key, 'line': lines[key], 'groups': [
            {'label': chr(65 + i), 'parsers': group['parsers'],
             'kind': classify(groups[0]['value'], group['value']) if i else None,
             'value': group['value']}
            for i, group in enumerate(groups)]})
    return rows, len(keys)
