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


def line_number(content, key):
    key = key.lstrip('\ufeff')
    content = content.lstrip('\ufeff')
    match = re.search(r'^[ \t]*(?:export[ \t]+)?' + re.escape(key) + r'[ \t]*(?:[=:]|$)',
                      content, re.MULTILINE)
    return content.count('\n', 0, match.start()) + 1 if match else None


def compare(readings, content):
    """Return differing rows and total key count."""
    names = [name for name in PARSERS if readings.get(name, {}).get('status') == 'ok']
    first_seen = {}
    for parser_index, name in enumerate(names):
        for key_index, key in enumerate(readings[name]['values']):
            first_seen.setdefault(key, (PARSERS.index(name), key_index))
    keys = sorted(first_seen, key=lambda key: (
        line_number(content, key) if line_number(content, key) is not None else float('inf'),
        first_seen[key]))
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
        rows.append({'key': key, 'line': line_number(content, key), 'groups': [
            {'label': chr(65 + i), 'parsers': group['parsers'],
             'kind': classify(groups[0]['value'], group['value']) if i else None,
             'value': group['value']}
            for i, group in enumerate(groups)]})
    return rows, len(keys)
