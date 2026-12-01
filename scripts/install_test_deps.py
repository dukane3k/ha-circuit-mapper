"""Install the test dependencies, including the frontend version that matches
the Home Assistant release pytest-homeassistant-custom-component pulled in.

Circuit Mapper depends on the frontend (for its sidebar panel), and the
frontend is not installed with Home Assistant core by default.
"""

import importlib.util
import json
import pathlib
import subprocess
import sys


def pip(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "install", *args], check=True)


pip("-r", str(pathlib.Path(__file__).parent.parent / "requirements_test.txt"))

spec = importlib.util.find_spec("homeassistant")
manifest = pathlib.Path(spec.origin).parent / "components" / "frontend" / "manifest.json"
frontend = next(
    r for r in json.loads(manifest.read_text())["requirements"]
    if r.startswith("home-assistant-frontend")
)
pip(frontend)
