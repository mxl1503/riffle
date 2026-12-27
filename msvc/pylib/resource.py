"""The Unix-only `resource` module for Riffle's scripts on Windows: upstream's own solver/windows_usage.py."""
import importlib.util
import os
from pathlib import Path

_file = Path(os.environ["SOLVER_ENGINE_DIR"]) / "windows_usage.py"
_spec = importlib.util.spec_from_file_location("windows_usage", _file)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
globals().update({k: v for k, v in vars(_module).items() if not k.startswith("_")})
