"""Only the version lives here; the rest is in pyproject.toml."""

from setuptools import setup

# GitHub writes the release tag here in the archive that apps install (.gitattributes asks for it).
TAG = "$Format:%(describe:tags=true)$"
setup(version=TAG.removeprefix("v").partition("-")[0] if TAG.startswith("v") else "0")
