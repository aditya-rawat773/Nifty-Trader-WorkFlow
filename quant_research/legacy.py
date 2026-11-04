"""Import repository helpers without going through their operational CLIs."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"

if (ROOT / "lib" / "niftyopt.py").is_file():
    from lib import niftyopt as N
else:
    import niftyopt as N

    SKILLS = ROOT.parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, SKILLS / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TA = load("quant_legacy_ta", "trader-analysis/ta.py")
RISK = load("quant_legacy_check", "trader-risk/check.py")
