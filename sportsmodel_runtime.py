from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


def ensure_sportsmodel_package() -> None:
    """Make the local sportsmodel package importable when scripts run from repo root.

    Some Windows/Python environments can fail to resolve the local package even when
    the repository root is the working directory. This bootstrap explicitly registers
    the package path without modifying global Python installation state.
    """
    try:
        import sportsmodel  # noqa: F401
        return
    except ModuleNotFoundError:
        pass

    package_dir = Path(__file__).resolve().parent / "sportsmodel"
    init_file = package_dir / "__init__.py"
    if not init_file.exists():
        raise ModuleNotFoundError(
            f"Local sportsmodel package not found at {package_dir}"
        )

    spec = importlib.util.spec_from_file_location(
        "sportsmodel",
        init_file,
        submodule_search_locations=[str(package_dir)],
    )
    if spec is None or spec.loader is None:
        raise ModuleNotFoundError("Unable to initialize local sportsmodel package")

    module = importlib.util.module_from_spec(spec)
    sys.modules["sportsmodel"] = module
    spec.loader.exec_module(module)
