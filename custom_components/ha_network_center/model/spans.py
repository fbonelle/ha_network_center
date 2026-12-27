"""A duration written in a log line: ``1h11m52s``, ``5m``, ``42s``, ``250ms``.

A number of seconds says nothing beyond a minute (``seconds=4312``), and a reader of a log has
no time to divide. The units are those every log reader knows (d, h, m, s, ms). Nothing is
rounded beyond the second, so that two lines can still be compared, and nothing is localized:
a log is written in English for whoever looks for a failure.
"""

from __future__ import annotations

from math import isfinite

_UNITS = (("d", 86400), ("h", 3600), ("m", 60), ("s", 1))


def span(seconds: float | None) -> str:
    """The duration as ``1d2h``, ``1h11m52s``, ``5m``, ``42s`` or ``250ms``; ``none`` when there is none."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return "none"
    # A whole number is finite, however large: asking would fail beyond what a float holds.
    if isinstance(seconds, float) and not isfinite(seconds):
        return "none"
    if seconds <= 0:
        return "0s"
    if seconds < 1:
        return f"{max(1, round(seconds * 1000))}ms"
    left, parts = round(seconds), []
    for unit, size in _UNITS:
        amount, left = divmod(left, size)
        if amount:
            parts.append(f"{amount}{unit}")
    return "".join(parts)
