
# User-installed plugins live outside the tracked tree and are imported as part
# of this package. Listed first, so one can override a built-in of the same id.
from pathlib import Path as _Path

__path__.insert(0, str(_Path(__file__).resolve().parent.parent / "user_plugins"))
