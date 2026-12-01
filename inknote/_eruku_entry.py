"""Load only the Inknote package into Eruku's independent Python environment."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    spec = spec_from_file_location("inknote", folder / "__init__.py", submodule_search_locations=[str(folder)])
    package = module_from_spec(spec)
    sys.modules["inknote"] = package
    spec.loader.exec_module(package)
    from inknote.eruku_worker import main

    main()
