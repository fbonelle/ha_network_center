"""The arrangement of a band, told as the panel of 2026.12.3.17 and before reads the Wi-Fi advice.

A page left open over an update runs the bundle of the version it was opened with, which does not
know an arrangement (``plan``) and would say that there is no advice. It is given the card it knows
for the main reason of the arrangement: the networks that meet, and the channel each should take.
The token is the one of the arrangement, so that what is set aside on one page is on the other.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .channel_plan import overlap

Place = Mapping[str, Any]
Span = tuple[int, int]


def told_before(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The advice for a page that does not know the arrangements."""
    cards = (_card(item, answer) if item["kind"] == "plan" else item for item in answer["advice"])
    return {**answer, "advice": [card for card in cards if card is not None]}


def _card(plan: Mapping[str, Any], answer: Mapping[str, Any]) -> dict[str, Any] | None:
    """The card a former page draws for one arrangement; None when it has no figure to say it with."""
    spans = {_radio(item): (item["low"], item["high"]) for item in answer["radios"] if item["band_ghz"] == plan["band_ghz"]}
    places: list[Place] = plan["places"]
    changing = [place for place in places if "to" in place]
    moves = [{"radios": place["radios"], **place["to"], **{key: place[key] for key in ("neighbours", "radar") if key in place}} for place in changing]
    card = {**{key: plan[key] for key in ("token", "level", "aside", "band_ghz", "radios", "utilization") if key in plan}, **({"to": moves} if moves else {})}
    why = plan["why"]
    if why == "wide":
        narrowed = [place for place in changing if place["to"]["width"] < place["from"]["width"]]
        home = [_name(item) for item in plan.get("home", ()) if item.get("state") == "freed"]
        return {**card, "kind": "wide", "radios": _radios(narrowed), **({"home": home} if home else {})}
    if why in ("overlap", "crowded", "shared"):
        # The first network to move that meets others, and these.
        for place in (changing or places):
            met = [other for other in places if other is not place and overlap(_span(place, spans), _span(other, spans))
                   and (why == "shared" or (other["from"]["channel"] != place["from"]["channel"]) == (why == "overlap"))]
            if met and why == "shared":
                return {**card, "kind": "shared", "radios": _radios([place, *met])}
            if met:
                return {**card, "kind": "between" if why == "overlap" else "crowded", "channel": place["from"]["channel"],
                        "radios": place["radios"], "others": _radios(met)}
    if why == "near":
        heard = {(item["name"], item["channel"]): (item["low"], item["high"]) for item in answer["home"]}
        for place in places:
            under = [item for item in plan["home"] if overlap(_span(place, spans), heard[item["name"], item["channel"]])]
            if under:
                return {**card, "kind": "near", "channel": place["from"]["channel"], "radios": place["radios"], "home": [_name(item) for item in under],
                        **({"home_channel": under[0]["to"]} if "to" in under[0] else {})}
    if why == "load":
        for place in changing:
            channel = place["from"]["channel"]
            busy = next((item["busy"] for item in answer.get("channels", ()) if (item["band_ghz"], item["channel"]) == (plan["band_ghz"], channel)), None)
            if busy is not None or "utilization" in card:
                return {**card, "kind": "loaded", "channel": channel, "radios": place["radios"], **({"utilization": [busy, busy]} if busy is not None else {})}
    return None


def _radio(item: Mapping[str, Any]) -> tuple[str, int]:
    return item["node_id"], item.get("index", 0)


def _radios(places: Iterable[Place]) -> list[Mapping[str, Any]]:
    return [radio for place in places for radio in place["radios"]]


def _name(home: Mapping[str, Any]) -> dict[str, Any]:
    return {"name": home["name"], "channel": home["channel"]}


def _span(place: Place, spans: Mapping[tuple[str, int], Span]) -> Span:
    """The frequencies a network takes for certain where it stands."""
    return spans[_radio(place["radios"][0])]
