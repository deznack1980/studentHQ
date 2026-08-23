import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()
