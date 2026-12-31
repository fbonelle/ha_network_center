"""The arrangement of a band, told as the panels of earlier versions read the Wi-Fi advice.

A page left open over an update runs the bundle of the version it was opened with. One of
2026.12.4.10 and before does not know what a band is for (``told_without_modes``): it is given the
arrangements it has words for; whether 40 MHz can stay on 2.4 GHz, a question such a page asked
apart, is left out, since what that band is for answers it. One of 2026.12.3.17 and before does not know an arrangement either
(``plan``) and would say that there is no advice: it is given the card it knows for the main
reason of the arrangement, the networks that meet and the channel each should take (``told_before``).
The token is the one of the arrangement, so that what is set aside on one page is on the other.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .channel_plan import Span, overlap, possible_spans

Place = Mapping[str, Any]

# The reasons of an arrangement a page that does not know the modes has no words for.
_NEW_WHY = ("room", "radar", "seen")


def told_without_modes(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The advice for a page that does not know what a band is for: what it has no words for is left out.

    ``answer`` holds the networks that share a place as advice (``sharing``): such a page reads
    them there, once per band, and only where the band has no arrangement it is given.
    """
    def known(item: Mapping[str, Any]) -> bool:
        if item["kind"] == "unseen":
            return False
        # Narrower to give each network its place is a reason it knows; narrower for the devices is not.
        return item["kind"] != "plan" or not (item["why"] in _NEW_WHY or (item["why"] == "narrow" and "apart" not in item))

    def reason(item: Mapping[str, Any]) -> str:
        """What makes the arrangement worth it, in the words such a page has."""
        if item["why"] == "keep":
            # The main network keeps its width once the others left: they were astride it, or on its very channel.
            [main] = [place for place in item["places"] if place.get("main")]
            return "overlap" if any(_meet(item, main, place, astride=True) for place in item["places"] if place is not main) else "crowded"
        return "shared" if item["why"] == "narrow" else str(item["why"])

    advice, planned = [], set()
    # The arrangement of a band comes before the places its networks share.
    for item in filter(known, answer["advice"]):
        if item["kind"] != "plan":
            advice.append(item)
        elif item["band_ghz"] not in planned:
            planned.add(item["band_ghz"])
            advice.append({**item, "why": reason(item)})
    # Several networks on 2.4 GHz, and no change to make there.
    slow = {(radio["network"], radio["channel"]) for radio in answer["radios"] if radio["band_ghz"] == 2.4}
    return {**answer, "advice": advice, "fine": {**answer["fine"], "spread": len(slow) > 1 and 2.4 not in planned}}


def told_before(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The advice for a page that does not know the arrangements."""
    cards = (_card(item, answer) if item["kind"] == "plan" else item for item in answer["advice"])
    return {**answer, "advice": [card for card in cards if card is not None]}


def _card(plan: Mapping[str, Any], answer: Mapping[str, Any]) -> dict[str, Any] | None:
    """The card a former page draws for one arrangement; None when it has no figure to say it with."""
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
            met = [other for other in places if other is not place and _meet(plan, place, other, astride=None if why == "shared" else why == "overlap")]
            if met and why == "shared":
                return {**card, "kind": "shared", "radios": _radios([place, *met])}
            if met:
                return {**card, "kind": "between" if why == "overlap" else "crowded", "channel": place["from"]["channel"],
                        "radios": place["radios"], "others": _radios(met)}
    if why == "near":
        heard = {(item["name"], item["channel"]): (item["low"], item["high"]) for item in answer["home"]}
        for place in places:
            under = [item for item in plan["home"] if all(overlap(room, heard[item["name"], item["channel"]]) for room in _rooms(plan, place))]
            if under:
                return {**card, "kind": "near", "channel": place["from"]["channel"], "radios": place["radios"], "home": [_name(item) for item in under],
                        **({"home_channel": under[0]["to"]} if "to" in under[0] else {})}
    if why == "load":
        for place in changing:
            channel = place["from"]["channel"]
            measured = {item["channel"]: item["busy"] for item in answer.get("channels", ()) if item["band_ghz"] == plan["band_ghz"]}
            # A wide channel may be busy elsewhere than on its first one, where the analysis may not have listened.
            beside = [figure for step, figure in measured.items() if any(overlap(mine, theirs) for mine in _rooms(plan, place) for theirs in possible_spans(plan["band_ghz"], step, 20))]
            busy = measured.get(channel, max(beside, default=None))
            if busy is not None or "utilization" in card:
                return {**card, "kind": "loaded", "channel": channel, "radios": place["radios"], **({"utilization": [busy, busy]} if busy is not None else {})}
    return None


def _rooms(plan: Mapping[str, Any], place: Place) -> tuple[Span, ...]:
    """The rooms a network may take where it stands: two for a 40 MHz channel of 2.4 GHz whose side is not known."""
    return possible_spans(plan["band_ghz"], place["from"]["channel"], place["from"]["width"])


def _meet(plan: Mapping[str, Any], place: Place, other: Place, astride: bool | None) -> bool:
    """Whether two networks share some frequencies for certain: on two channels (``astride``), on one, or either way."""
    return (all(overlap(mine, theirs) for mine in _rooms(plan, place) for theirs in _rooms(plan, other))
            and (astride is None or (place["from"]["channel"] != other["from"]["channel"]) == astride))


def _radios(places: Iterable[Place]) -> list[Mapping[str, Any]]:
    return [radio for place in places for radio in place["radios"]]


def _name(home: Mapping[str, Any]) -> dict[str, Any]:
    return {"name": home["name"], "channel": home["channel"]}
