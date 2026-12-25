"""Group parser readings and explain differences."""

from bisect import bisect_left
from collections import Counter
import re

PARSERS = ('python-dotenv', 'node', 'dotenv', 'compose', 'kubectl')
UNDEFINED = object()
ESCAPES = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}
NAME_REFERENCE = re.compile(r'(\$[A-Za-z_][A-Za-z0-9_]*)')
REFERENCE = re.compile(r'(\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*)')


def _without_escapes(value):
    """Decode escapes such as \\n and drop other backslashes, for comparison only."""
    decoded = re.sub(r'\\([abfnrtv])', lambda match: ESCAPES[match.group(1)], value)
    return decoded.replace('\\', '')


def _cut_at_first_line(full, part):
    """Whether part is only the first line of a quoted value that spans lines."""
    if part[:1] not in ('"', "'", '`'):
        return False
    return _without_escapes(full.replace('\r\n', '\n')).startswith(_without_escapes(part[1:]) + '\n')


def _split_references(text):
    """Return the literal parts of text and the references between them."""
    # An unclosed '${' is literal. Looking for '${...}' only up to the last '}'
    # means every '${' there is closed, so the scan stays linear.
    end = text.rfind('}') + 1
    parts = REFERENCE.split(text[:end])
    tail = NAME_REFERENCE.split(text[end:])
    parts[-1] += tail[0]
    parts += tail[1:]
    return parts[::2], parts[1::2]


def _contains_all(text, references):
    """Whether every reference is a substring of text, without a full scan for each."""
    # '$NAME' can only start a longer name; '${...}' can only end at a '}'.
    names = sorted(NAME_REFERENCE.findall(text))
    braces = sorted(part[::-1] for part in text.split('}')[:-1])
    for reference in references:
        if reference.endswith('}'):
            candidates, prefix = braces, reference[-2::-1]
        else:
            candidates, prefix = names, reference
        index = bisect_left(candidates, prefix)
        if index == len(candidates) or not candidates[index].startswith(prefix):
            return False
    return True


def _expands_to(text, value):
    """Whether value is text with at least one variable reference replaced."""
    text, value = _without_escapes(text), _without_escapes(value)
    literals, references = _split_references(text)
    remaining = Counter(_split_references(value)[1])
    if not Counter(references) - remaining:
        return False
    # A reference that text does not contain cannot be left over from it.
    if not _contains_all(text, remaining):
        return False
    first, *middle, last = literals
    end = len(value) - len(last)
    if len(first) > end or not (value.startswith(first) and value.endswith(last)):
        return False
    position = len(first)
    for literal in middle:
        position = value.find(literal, position, end)
        if position < 0:
            return False
        position += len(literal)
    return True


def _is_quoted(value):
    return len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"


def _quotes_kept(a, x):
    """Whether x still has the surrounding quotes that a does not have."""
    if not _is_quoted(x):
        return False
    if not _is_quoted(a):
        # '\"x\"' and '"x"' differ in the backslashes; the quotes are in both.
        return _without_escapes(a) != _without_escapes(x)
    # The value itself is quoted, as in "'x'" or "\"x\"", and x has one more pair.
    inner = x[1:-1]
    if x[0] == '"':
        return inner == a or _without_escapes(inner) == _without_escapes(a)
    return inner == a or re.sub(r"\\([\\'])", r'\1', inner) == a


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
    # Check first: the expanded text can still contain '$' or happen to be quoted.
    if _expands_to(x, a):
        return 'not_expanded'
    if _expands_to(a, x):
        return 'expanded'
    # kubectl also keeps whitespace around the value; look past it for quotes and comments.
    trimmed = x.strip()
    # Check comments before quotes: '"open # say "hi"' starts and ends with '"', but its
    # last quote belongs to the comment.
    if a.startswith(x) and a[len(x):].lstrip().startswith('#'):
        return 'cut_at_hash'
    if any(text.startswith(a) and text[len(a):].lstrip().startswith('#') for text in (x, trimmed)):
        return 'comment_kept'
    # Check before quotes: in '`"x"`' the double quotes belong to the value.
    if f'`{x}`' == a.strip() or f'`{a}`' == trimmed:
        return 'backticks'
    # The other parser kept both the quotes and the comment after them.
    if any(trimmed.startswith(quote + a + quote) and trimmed[len(a) + 2:].lstrip().startswith('#')
           for quote in "\"'`"):
        return 'comment_kept'
    if a.startswith(f'`{x}`') and a[len(x) + 2:].lstrip().startswith('#'):
        return 'cut_at_hash'
    quoted = re.match(r'"((?:\\.|[^"\\])*)"\s*#', trimmed, re.DOTALL)
    if quoted and _without_escapes(quoted.group(1)) == _without_escapes(a):
        return 'comment_kept'
    # Inside single quotes only \\ and \' are escapes; '\n' stays two characters.
    quoted = re.match(r"'((?:\\.|[^'\\])*)'\s*#", trimmed, re.DOTALL)
    if quoted and re.sub(r"\\([\\'])", r'\1', quoted.group(1)) == a:
        return 'comment_kept'
    if _quotes_kept(a, trimmed):
        return 'quotes_kept'
    if x.strip() == a.strip():
        return 'whitespace'
    if x.replace('\r\n', '\n') == a.replace('\r\n', '\n'):
        return 'line_endings'
    # A '$' on a line the other parser never reached says nothing about expansion.
    if _cut_at_first_line(a, x) or _cut_at_first_line(x, a):
        return 'other'
    if '$' in x and '$' not in a:
        return 'not_expanded'
    if '$' in a and '$' not in x:
        return 'expanded'
    if x.replace('$$', '$') == a or a.replace('$$', '$') == x:
        return 'dollar_escape'
    if x.strip('`') == a.strip('`'):
        return 'backticks'
    if (x.replace('\\', '') == a.replace('\\', '')
            or _without_escapes(x) == _without_escapes(a)):
        return 'backslashes'
    return 'other'


def _new_index():
    """Lines of definitions all parsers read, those only some read, and key aliases."""
    # Only some parsers read 'KEY: value', 'KEY:value', and a bare 'KEY'.
    return {}, {name: {} for name in PARSERS}, {'python-dotenv': {}, 'dotenv': {}, 'compose': {}}


def _line_numbers(content):
    """Index assignments, lines inside quoted values, and raw lines in one scan."""
    outside = _new_index()
    inside = _new_index()
    raw_numbers = {}

    def define(line, number, index=outside):
        numbers, partial, aliases = index
        # python-dotenv reads 'KEY # note' as KEY without a value, even with '=' in the comment.
        # The possessive '?+' keeps the prefix in 'export # note' from being taken as the key.
        bare = re.match(r"[ \t]*(?:export[ \t]+)?+(?:'([^']+)'|([^=#\s]+))[ \t]*#", line)
        if bare:
            partial['python-dotenv'].setdefault(bare.group(1) or bare.group(2), number)
        # npm dotenv skips a BOM before a key as whitespace, on any line.
        after_bom = line.lstrip(' \t\ufeff')
        if after_bom != line.lstrip(' \t'):
            npm = _assignment(after_bom)
            if npm is not None and 'dotenv' in npm[2]:
                aliases['dotenv'].setdefault(npm[0], number)
        assignment = _assignment(line)
        if assignment is None:
            return None
        key, _, readers = assignment
        if readers == PARSERS:
            numbers.setdefault(key, number)
        else:
            for name in readers:
                partial[name].setdefault(key, number)
        # compose ends a key at ':' even before '='; python-dotenv unquotes 'KEY'.
        alternate = re.match(r"'([^']+)'$|([^:]+):", key)
        if alternate:
            parser = 'python-dotenv' if alternate.group(1) else 'compose'
            aliases[parser].setdefault(alternate.group(1) or alternate.group(2), number)
        return assignment

    quote = None
    skipped = []
    ambiguous_quote = False
    # A CR-only file has physical lines even without any LF characters.
    separator = '\n' if '\n' in content else '\r'
    if content.startswith('\ufeff'):
        # Node keeps the BOM and any indentation after it in the first key.
        outside[0][re.split(r'[=\r\n]', content, maxsplit=1)[0].rstrip(' \t')] = 1
    for number, line in enumerate(content.lstrip('\ufeff').split(separator), 1):
        for segment in line.split('\r'):
            raw = segment.lstrip(' \t')
            for candidate in (raw, re.sub(r'^export[ \t]+', '', raw, count=1)):
                key = candidate.split('=', 1)[0].rstrip(' \t')
                if key:
                    raw_numbers.setdefault(key, number)
        line = line.removesuffix('\r')
        if quote is not None:
            # A parser that sees an unclosed quote on an earlier line may read this one.
            define(line, number, inside)
            if _closes_quote(line, quote):
                # A separate quoted assignment may end a parser's earlier value.
                closing = _assignment(line) if ambiguous_quote else None
                if (closing is not None and closing[1].startswith(quote)
                        and _closes_quote(closing[1][1:], quote)):
                    for skipped_number, skipped_line in skipped:
                        define(skipped_line, skipped_number)
                quote = None
                skipped.clear()
            else:
                skipped.append((number, line))
            continue
        assignment = define(line, number)
        if assignment is None:
            continue
        value = assignment[1]
        if value and value[0] in "\"'`" and not _closes_quote(value[1:], value[0]):
            quote = value[0]
            skipped = []
            ambiguous_quote = quote == '"' and re.search(r'\\"[ \t]*(#.*)?$', value)
    # With no closing quote, other parsers may treat the following lines as keys.
    if quote is not None:
        for number, line in skipped:
            define(line, number)
    return outside, inside, raw_numbers


def _find_line(index, key, parsers=PARSERS):
    """Locate a key, using only definitions and aliases of the parsers that read it."""
    *scopes, raw_numbers = index
    for name in dict.fromkeys((key, key.lstrip('\ufeff'))):
        for numbers, partial, aliases in scopes:
            lines = [partial[parser][name] for parser in parsers if name in partial[parser]]
            if name in numbers:
                lines.append(numbers[name])
            if not lines:
                lines = [aliases[parser][name] for parser in parsers if name in aliases.get(parser, {})]
            if lines:
                return min(lines)
        if name in raw_numbers:
            return raw_numbers[name]
    return None


def _assignment(line):
    """Return the key, the raw value, and the parsers that read this form of line."""
    line = line.lstrip(' \t')
    if not line or line.startswith('#'):
        return None
    line = re.sub(r'^export[ \t]+', '', line, count=1)
    equal = line.find('=')
    colon = re.match(r'^([^=:\s]+)[ \t]*:[ \t]*', line)
    colon_space = colon and any(char in ' \t' for char in line[colon.end(1):colon.end()])
    readers = PARSERS
    if colon and (equal < 0 or (colon.end() <= equal and colon_space)):
        key, value = colon.group(1), line[colon.end():].lstrip(' \t')
        # npm dotenv needs the ':' right after the key and whitespace or a line end after it.
        npm_reads = re.match(r':(\s|$)', line[colon.end(1):])
        readers = ('dotenv', 'compose') if npm_reads else ('compose',)
    elif equal >= 0:
        key, value = line[:equal].rstrip(' \t'), line[equal + 1:].lstrip(' \t')
    else:
        key, value = line.rstrip(' \t'), ''
        readers = ('python-dotenv', 'kubectl')
    return (key, value, readers) if key else None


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
