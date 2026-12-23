"""Compare readings of .env files from real parsers."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("env-twinread")
except PackageNotFoundError:  # imported from a source checkout that is not installed
    __version__ = "unknown"
