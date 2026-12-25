"""Entry point: ``python -m hnc_listener`` runs the listener.

``python -m hnc_listener health`` is the container check, and ``python -m hnc_listener remove``
clears from the broker everything a listener taken out of service retained there.
"""

from __future__ import annotations

import sys


def main() -> int:
    """Answer the container check, or run the command asked for.

    Docker asks the check twice a minute, in a process of its own: it imports nothing of the
    service, whose libraries take ten times as long to load as the check itself.
    """
    if sys.argv[1:] == ["health"]:
        from .health import check

        return check()
    from .commands import run

    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
