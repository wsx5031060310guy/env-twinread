"""G1 reproductions for parser keys that keep raw line prefixes."""

import json
import shutil

import pytest

from test_review_fixes import run_cli


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
@pytest.mark.parametrize(('content', 'expected'), [
    (b'export API_KEY=\nexport REGION=us#1\n',
     [('API_KEY', 1), ('export API_KEY', 1), ('REGION', 2)]),
    (b'A=1\nexport = x\n', [('export', 2)]),
    (b'A=\n #PORT=5432\n', [('#PORT', 2)]),
    (b'\xef\xbb\xbf# note a=b\nA=1\n', [('\ufeff# note a', 1)]),
])
def test_raw_parser_keys_keep_source_line_in_json(tmp_path, content, expected):
    path = tmp_path / 'raw-key.env'
    path.write_bytes(content)
    result = run_cli(path, '--json', '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report['parsers']['node']['status'] == 'ok'
    assert [(row['key'], row['line']) for row in report['keys']] == expected


@pytest.mark.skipif(not shutil.which('node'), reason='node unavailable')
def test_export_empty_text_keeps_source_order_and_line(tmp_path):
    path = tmp_path / 'export_empty.env'
    path.write_bytes(b'export API_KEY=\nexport REGION=us#1\n')
    result = run_cli(path, '--parsers', 'python-dotenv,node')
    assert result.returncode == 1
    lines = [line for line in result.stdout.splitlines() if 'different readings' in line]
    assert lines == [
        'API_KEY  (line 1)  2 different readings',
        'export API_KEY  (line 1)  2 different readings',
        'REGION  (line 2)  2 different readings',
    ]
