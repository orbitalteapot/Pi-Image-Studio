"""Shared by the tests. Run them all with: python3 -m unittest discover -s tests"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "builder"))

from piimage import settings  # noqa: E402


def values(**changed: str) -> settings.Values:
    return {**settings.defaults(), "FIRST_USER_NAME": "kari", "FIRST_USER_PASS": "hunter22", **changed}


class ProjectTest(unittest.TestCase):
    """A test with an empty project folder."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temporary = Path(folder.name)
        self.project = self.temporary / "project"
        (self.project / "customize").mkdir(parents=True)

    def put(self, name: str, content: str | bytes) -> Path:
        """Creates a file in customize/"""
        path = self.project / "customize" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        return path
