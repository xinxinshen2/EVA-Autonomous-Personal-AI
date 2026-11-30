"""Backward-compatible entry point; implementation lives in skills/grass/."""
import sys
from skills.grass import grass as _impl

if __name__ == "__main__":
    raise SystemExit(_impl.main())
else:
    sys.modules[__name__] = _impl
