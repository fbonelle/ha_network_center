"""What an alert says: one message for everything there is to tell a recipient, in Home Assistant's language.

These helpers work on plain data. An equipment name is data from the administrator or the
network: it is cut to one printable line, and escaped where the reader renders Markdown.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from homeassistant.util import dt as dt_util

from .alert_outages import What

# The equipment one message describes; the others are counted. A push service cuts a longer text.
MOST_ITEMS = 10
_LONGEST_NAME = 80
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+!|<>~&])")
# A value named in a sentence of the catalogs.
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")

# The words of the messages, in English: the catalog of Home Assistant's language replaces them.
WORDS: dict[str, str] = {
    "down": "{name} no longer answers", "downs": "{count} devices no longer answer",
    "back": "{name} answers again", "backs": "{count} devices answer again",
    "was": "{name} was away for {duration}", "changes": "{count} network changes",
    "morning": "This morning: {title}", "quiet_over": "Silent hours over: {title}",
    "since": "Since {time}", "under": "under {parent}", "behind": "devices behind it: {count}",
    "absent": "Away for {duration}, from {start} to {end}", "from_to": "From {start} to {end}",
    "down_line": "{name} has not answered since {time}.", "back_line": "{name} has answered again since {time}.",
    "was_line": "{name} was away for {duration}, from {start} to {end}.",
    "uplink_down": "{name} lost its cable", "uplink_since": "On Wi-Fi since {time}. It works, often more slowly.",
    "uplink_back": "{name} is on its cable again", "uplink_without": "Without its cable for {duration}, from {start} to {end}",
    "uplink_was": "{name} was without its cable for {duration}",
    "uplink_down_line": "{name} has gone on by Wi-Fi without its cable since {time}.",
    "uplink_back_line": "{name} has been on its cable again since {time}.",
    "uplink_was_line": "{name} was without its cable for {duration}, from {start} to {end}.",
    "internet_down": "Internet is down", "internet_back": "Internet is back",
    "internet_lan": "The home network works.", "internet_was": "Down for {duration}, from {start} to {end}.",
    "internet_was_line": "Internet was down for {duration}, from {start} to {end}.",
    "internet_down_line": "Internet has been down since {time}.",
    "meanwhile": "Meanwhile:", "late": "sent late", "more": "… and {count} more",
    "minutes": "{minutes} min", "hours": "{hours} h {minutes} min", "days": "{days} d {hours} h",
    "clock": "{hour}:{minute}", "date": "{month}-{day} {time}",
}


@dataclass(frozen=True)
class Item:
    """One thing to tell: an equipment, or the Internet access (``name`` is None), and what became of it."""

    kind: Literal["down", "back", "was"]
    name: str | None
    since: float
    until: float | None = None
    parent: str | None = None
    behind: int = 0
    # An equipment that does not answer, or an access point that goes on without its cable.
    what: What = "absence"


def band_text(band: str, language: str) -> str:
    """A Wi-Fi band as the language of Home Assistant writes its decimals: "2.4 GHz", "2,4 GHz"."""
    return f"{band if language.startswith('en') else band.replace('.', ',')}\u00a0GHz"


def plain(name: str) -> str:
    """A name as one printable line."""
    text = "".join(char if char.isprintable() else " " for char in name)
    return " ".join(text.split())[:_LONGEST_NAME]


def escaped(text: str) -> str:
    """A text for a reader that renders Markdown, Home Assistant's own notifications."""
    return _MARKDOWN.sub(r"\\\1", text).replace("\n", "  \n")


class Writer:
    """Writes alerts with the words of one language."""

    def __init__(self, words: Mapping[str, str]) -> None:
        self.words = {**WORDS, **words}

    def say(self, key: str, **values: object) -> str:
        """The sentence of ``key`` with its values, each written as it is.

        One pass over the sentence: a value is never read again, so a name that holds what
        looks like a placeholder (``{count}``) stays what its owner typed.
        """
        return _PLACEHOLDER.sub(lambda found: str(values[found[1]]) if found[1] in values else found[0], self.words[key])

    def moment(self, at: float, now: float) -> str:
        """The local time, with its day when it is not today."""
        local, today = (dt_util.as_local(dt_util.utc_from_timestamp(value)) for value in (at, now))
        clock = self.say("clock", hour=local.strftime("%H"), minute=local.strftime("%M"))
        return clock if local.date() == today.date() else self._dated(local, clock)

    def _dated(self, local: datetime, clock: str) -> str:
        return self.say("date", day=local.strftime("%d"), month=local.strftime("%m"), time=clock)

    def duration(self, seconds: float) -> str:
        minutes = max(1, round(seconds / 60))
        if minutes < 60:
            return self.say("minutes", minutes=minutes)
        if minutes < 1440:
            return self.say("hours", hours=minutes // 60, minutes=f"{minutes % 60:02d}")
        return self.say("days", days=minutes // 1440, hours=minutes % 1440 // 60)

    def compose(self, items: Sequence[Item], now: float, *, lan: bool = False, late: bool = False,
                held: bool = False) -> tuple[str, str]:
        """The title and the text of one message.

        ``lan``: the home network answers while the Internet access does not. ``late``: a
        former attempt failed. ``held``: the message waited for the end of the silent hours.
        """
        internet = next((item for item in items if item.name is None), None)
        others = [item for item in items if item.name is not None]
        if internet is not None and not held:
            title, text = self._internet(internet, others, now, lan)
        elif len(items) == 1:
            title, text = self._single(items[0], now)
        else:
            title, text = self._many(items, now)
        if late:
            text = f"{text} · {self.say('late')}" if "\n" not in text else f"{text}\n({self.say('late')})"
        if held:
            morning = dt_util.as_local(dt_util.utc_from_timestamp(now)).hour < 12
            title = self.say("morning" if morning else "quiet_over", title=title)
        return title, text

    def _internet(self, internet: Item, others: Sequence[Item], now: float, lan: bool) -> tuple[str, str]:
        if internet.kind == "down" or internet.until is None:
            lines = [self.say("since", time=self.moment(internet.since, now)) + "." + (" " + self.say("internet_lan") if lan else "")]
            return self.say("internet_down"), "\n".join([*lines, *self._lines(others, now)])
        lines = [self.say("internet_was", **self._span(internet, now))]
        if others:
            lines += [self.say("meanwhile"), *self._lines(others, now)]
        return self.say("internet_back"), "\n".join(lines)

    def _single(self, item: Item, now: float) -> tuple[str, str]:
        if item.name is None:
            return self._internet(item, (), now, False)
        name = plain(item.name)
        if item.what == "uplink":
            if item.kind == "down":
                return self.say("uplink_down", name=name), self.say("uplink_since", time=self.moment(item.since, now))
            without = self._span(item, now)
            return (self.say("uplink_was", name=name, **without), self.say("from_to", **without)) if item.kind == "was" else (
                self.say("uplink_back", name=name), self.say("uplink_without", **without))
        if item.kind == "down":
            parts = [self.say("since", time=self.moment(item.since, now))]
            if item.parent:
                parts.append(self.say("under", parent=plain(item.parent)))
            if item.behind:
                parts.append(self.say("behind", count=item.behind))
            return self.say("down", name=name), " · ".join(parts)
        span = self._span(item, now)
        if item.kind == "was":
            return self.say("was", name=name, **span), self.say("from_to", **span)
        return self.say("back", name=name), self.say("absent", **span)

    def _many(self, items: Sequence[Item], now: float) -> tuple[str, str]:
        kinds = {item.kind for item in items if item.name is not None}
        absences = all(item.what == "absence" for item in items)
        downs = [item for item in items if item.kind == "down" and item.name is not None and item.what == "absence"]
        if downs:
            title = self.say("down", name=plain(downs[0].name or "")) if len(downs) == 1 else self.say("downs", count=len(downs))
        elif kinds == {"back"} and absences and all(item.name is not None for item in items):
            title = self.say("backs", count=len(items))
        else:
            title = self.say("changes", count=len(items))
        return title, self._together(items, now) or "\n".join(self._lines(items, now))

    def _together(self, items: Sequence[Item], now: float) -> str | None:
        """The names behind the one time they share, when they all went, or all came back, within the same minute."""
        kinds = {item.kind for item in items}
        spans = {(self.moment(item.since, now), self.moment(item.until, now) if item.until is not None else None) for item in items}
        if len(spans) != 1 or kinds not in ({"down"}, {"back"}) or any(item.name is None or item.what != "absence" for item in items):
            return None
        start, end = next(iter(spans))
        names = ", ".join(plain(item.name or "") for item in items[:MOST_ITEMS])
        if len(items) > MOST_ITEMS:
            names += " " + self.say("more", count=len(items) - MOST_ITEMS)
        return (self.say("since", time=start) if end is None else self.say("from_to", start=start, end=end)) + " · " + names

    def _span(self, item: Item, now: float) -> dict[str, str]:
        end = item.until if item.until is not None else now
        return {"duration": self.duration(end - item.since), "start": self.moment(item.since, now), "end": self.moment(end, now)}

    def _lines(self, items: Sequence[Item], now: float) -> list[str]:
        """One sentence per item: what is still down first, then the ends the reader waits for, then what came and went."""
        order = {"down": 0, "back": 1, "was": 2}
        ranked = sorted(items, key=lambda item: (item.name is not None, order[item.kind], item.since))
        lines = [self._line(item, now) for item in ranked[:MOST_ITEMS]]
        if len(ranked) > MOST_ITEMS:
            lines.append(self.say("more", count=len(ranked) - MOST_ITEMS))
        return lines

    def _line(self, item: Item, now: float) -> str:
        if item.name is None:
            if item.kind == "down":
                return self.say("internet_down_line", time=self.moment(item.since, now))
            return self.say("internet_was_line", **self._span(item, now))
        name = plain(item.name)
        if item.what == "uplink":
            if item.kind == "was":
                return self.say("uplink_was_line", name=name, **self._span(item, now))
            since = item.since if item.kind == "down" else item.until if item.until is not None else now
            return self.say(f"uplink_{item.kind}_line", name=name, time=self.moment(since, now))
        if item.kind == "down":
            return self.say("down_line", name=name, time=self.moment(item.since, now))
        if item.kind == "back":
            return self.say("back_line", name=name, time=self.moment(item.until if item.until is not None else now, now))
        return self.say("was_line", name=name, **self._span(item, now))
