"""Import the HA-free packages without Home Assistant installed."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def package(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path / "__init__.py", submodule_search_locations=[str(path)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def core():
    package("hla_core", ROOT / "custom_components/home_live_activities/core")
    import hla_core.contract, hla_core.custom, hla_core.engine, hla_core.live_updates, hla_core.notifications, hla_core.provider_setup, hla_core.storage, hla_core.view, hla_core.presets  # noqa: E401,F401
    return sys.modules["hla_core"]


def provider():
    package("hla_provider", ROOT / "provider/hla_provider")
    import hla_provider.apns  # noqa: F401
    return sys.modules["hla_provider"]
