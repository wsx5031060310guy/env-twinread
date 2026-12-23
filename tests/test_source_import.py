"""The package can be imported from a source checkout that was never installed."""

from importlib.metadata import version
from pathlib import Path
import subprocess
import sys

import env_twinread

SRC = Path(__file__).resolve().parent.parent / 'src'


def test_import_without_installed_metadata(tmp_path):
    # Copy only the package: an editable install may leave *.egg-info next to it.
    package = tmp_path / 'env_twinread'
    package.mkdir()
    for name in ('__init__.py', 'compare.py'):
        (package / name).write_bytes((SRC / 'env_twinread' / name).read_bytes())
    # -I and -S keep site-packages, and so the installed metadata, out of sys.path.
    script = ('import sys; sys.path.insert(0, sys.argv[1]); import env_twinread; '
              'from env_twinread.compare import classify; '
              'print(env_twinread.__version__, classify("a", None))')
    result = subprocess.run([sys.executable, '-I', '-S', '-c', script, str(tmp_path)],
                            capture_output=True, text=True, timeout=35)
    assert (result.returncode, result.stdout) == (0, 'unknown no_value\n'), result.stderr


def test_installed_version_comes_from_metadata():
    assert env_twinread.__version__ == version('env-twinread') != 'unknown'
