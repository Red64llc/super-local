from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
CONFIGS = ROOT / "configs"  # one file per configuration to test
RUNS = ROOT / "runs"  # working files and keys, never committed
RESULTS = ROOT / "results"  # committed: measurements and report. The spending record in it is yours alone and is not
