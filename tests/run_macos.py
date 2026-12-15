"""Run shared/Linux adapter regressions, then native Mac backend tests.

Legacy hardware fixtures select Linux explicitly; new Mac tests exercise the
Mac adapter separately. No physical radio or microphone is opened by this runner.
"""

import contextlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
os.chdir(ROOT)
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="icomzero-macos-tests-")
original = ImageFont.truetype


def fixture_font(path, *args, **kwargs):
    if isinstance(path, str) and path.startswith("/usr/share/fonts/truetype/dejavu/"):
        path = (
            "/System/Library/Fonts/Menlo.ttc"
            if "Mono" in path
            else "/System/Library/Fonts/Helvetica.ttc"
        )
    return original(path, *args, **kwargs)


ImageFont.truetype = fixture_font
shared = unittest.TestSuite(
    unittest.defaultTestLoader.discover("tests", pattern=p.name)
    for p in sorted((ROOT / "tests").glob("test_*.py"))
    if p.name != "test_macos.py"
)
with contextlib.ExitStack() as stack:
    for module in list(sys.modules.values()):
        name = getattr(module, "__file__", None)
        if name and Path(name).parent == ROOT / "app" and hasattr(module, "is_macos"):
            stack.enter_context(patch.object(module, "is_macos", return_value=False))
    result = unittest.TextTestRunner(verbosity=2).run(shared)
native = unittest.defaultTestLoader.discover("tests", pattern="test_macos.py")
mac_result = unittest.TextTestRunner(verbosity=2).run(native)
raise SystemExit(not (result.wasSuccessful() and mac_result.wasSuccessful()))
