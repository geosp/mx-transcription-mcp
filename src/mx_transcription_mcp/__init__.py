"""The mx_transcription_mcp package. README.md says what it is for."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mx-transcription-mcp")
except PackageNotFoundError:  # run from source without installing (uv always installs it)
    __version__ = "0+unknown"
