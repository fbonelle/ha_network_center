"""Dating the last answer of an equipment that was already silent, from recorded states."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from homeassistant.core import State

from custom_components.ha_network_center.runtime.answer_history import last_answer_from_states, recorded_last_answers

START = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def state(value: str, minutes: int) -> State:
    """A synthetic recorded state of a ping entity, changed `minutes` after START."""
    at = START + timedelta(minutes=minutes)
    return State("binary_sensor.synthetic_ping", value, last_changed=at, last_reported=at, last_updated=at)


class LastAnswerTests(unittest.TestCase):
    def test_end_of_the_last_answering_state(self) -> None:
        states = [state("on", 0), state("off", 30), state("on", 40), state("off", 95)]
        self.assertEqual(last_answer_from_states(states), (START + timedelta(minutes=95)).timestamp())

    def test_order_of_the_recorded_rows_does_not_matter(self) -> None:
        states = [state("off", 95), state("on", 40), state("on", 0), state("off", 30)]
        self.assertEqual(last_answer_from_states(states), (START + timedelta(minutes=95)).timestamp())

    def test_unavailable_after_an_answer_still_dates_it(self) -> None:
        self.assertEqual(last_answer_from_states([state("on", 0), state("unavailable", 12)]),
                         (START + timedelta(minutes=12)).timestamp())

    def test_uptime_kuma_up_counts_as_an_answer(self) -> None:
        self.assertEqual(last_answer_from_states([state("up", 0), state("down", 5)]),
                         (START + timedelta(minutes=5)).timestamp())

    def test_no_answer_in_the_records(self) -> None:
        self.assertIsNone(last_answer_from_states([state("off", 0), state("unavailable", 5)]))
        self.assertIsNone(last_answer_from_states([]))

    def test_still_answering_has_no_silence_to_date(self) -> None:
        self.assertIsNone(last_answer_from_states([state("off", 0), state("on", 5)]))


class RecorderTests(unittest.IsolatedAsyncioTestCase):
    async def test_without_recorder_nothing_is_read(self) -> None:
        hass = MagicMock()
        hass.config.components = set()
        self.assertEqual(await recorded_last_answers(hass, {uuid4(): ("binary_sensor.synthetic_ping",)}), {})

    async def read(self, rows: list[State] | dict[str, list[State]]) -> tuple[dict[str, float], MagicMock]:
        hass = MagicMock()
        hass.config.components = {"recorder"}
        node_id = uuid4()
        instance = MagicMock(keep_days=10)

        async def run(job, *args):  # noqa: ANN001, ANN202 - stands in for the executor
            return job(*args)

        instance.async_add_executor_job = AsyncMock(side_effect=run)
        def newest_first(entity_id: str) -> list[State]:
            return sorted(rows[entity_id] if isinstance(rows, dict) else rows, key=lambda item: item.last_changed, reverse=True)

        with (patch("homeassistant.components.recorder.get_instance", return_value=instance),
              patch("homeassistant.components.recorder.history.state_changes_during_period",
                    side_effect=lambda _hass, _start, **kwargs: {kwargs["entity_id"]: newest_first(kwargs["entity_id"])}) as read):
            answers = await recorded_last_answers(hass, {node_id: tuple(rows) if isinstance(rows, dict) else ("binary_sensor.synthetic_ping",)})
        return {key.hex: value for key, value in answers.items()}, read

    async def test_reads_each_entity_once_in_the_recorder_executor(self) -> None:
        answers, read = await self.read([state("on", 0), state("off", 20)])
        self.assertEqual(list(answers.values()), [(START + timedelta(minutes=20)).timestamp()])
        self.assertEqual(read.call_count, 1)
        options = read.call_args.kwargs
        self.assertTrue(options["no_attributes"] and options["descending"])
        self.assertFalse(options["include_start_time_state"])

    async def test_an_equipment_read_by_several_trackers_is_dated_by_the_last_that_saw_it(self) -> None:
        answers, read = await self.read({
            "device_tracker.router": [state("home", 0), state("not_home", 20)],
            "device_tracker.scan": [state("home", 0), state("unavailable", 35), state("not_home", 40)],
            "device_tracker.never": [state("not_home", 0), state("unavailable", 50)]})
        self.assertEqual(list(answers.values()), [(START + timedelta(minutes=35)).timestamp()])
        self.assertEqual(read.call_count, 3)

    async def test_an_answer_behind_many_restarts_is_still_dated(self) -> None:
        # A day of restarts adds an "unavailable" change and the state after it, again and again.
        restarts = [state("unavailable" if n % 2 else "off", 60 + n) for n in range(60)]
        answers, _ = await self.read([state("on", 0), state("off", 30), *restarts])
        self.assertEqual(list(answers.values()), [(START + timedelta(minutes=30)).timestamp()])


if __name__ == "__main__":
    unittest.main()
