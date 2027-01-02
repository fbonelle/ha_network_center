"""The outcome of the last send: one owner, through Home Assistant's own store."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import HomeAssistantError

from custom_components.ha_network_center.alerts import delivery_log, notifications
from custom_components.ha_network_center.alerts.delivery_log import DELIVERIES, DeliveryLog, remove_deliveries

from .real_store import RealStoreTestCase

KEY = "ha_network_center.delivery"


class DeliveryLogTests(RealStoreTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.hass.services = MagicMock(async_call=AsyncMock())
        self.hass.states = MagicMock()
        self.hass.states.get.return_value = Obj(state="unknown", attributes={})

    async def opened(self) -> DeliveryLog:
        log = DeliveryLog(self.hass)
        await log.open()
        return log

    async def send(self, purpose: str = "absence") -> bool:
        return await notifications.send_alert(self.hass, "notify.demo", "Title", "Text", purpose)

    async def test_a_removal_before_the_delayed_write_leaves_nothing_behind(self):
        log = await self.opened()
        self.assertTrue(await self.send())
        await self.advance(0.5)
        # The unload did not write it: the removal is the last to hold the record.
        await remove_deliveries(self.hass)
        following = await self.opened()
        self.assertIsNone(following.last, "installed again, nothing was ever sent")
        await self.advance(1.5)
        self.assertEqual((self.stored(KEY), following.last), (None, None))
        log.note("absence", "delivered")
        await self.advance(2)
        self.assertEqual((self.stored(KEY), log.last["purpose"]), (None, "absence"), "a closed record takes nothing more")

    async def test_a_removal_after_the_unload_finds_the_file_and_erases_it(self):
        log = await self.opened()
        await self.send()
        log.close()
        await log.store.async_save(log.payload())
        self.assertEqual(self.stored(KEY)["outcome"], "delivered")
        await remove_deliveries(self.hass)
        await self.advance(2)
        self.assertEqual((self.stored(KEY), self.hass.data.get(DELIVERIES)), (None, None))

    async def test_a_send_that_ends_after_the_unload_is_told_to_nobody(self):
        ends = asyncio.Event()

        async def slow(*_args, **_kwargs):
            await ends.wait()

        former = await self.opened()
        self.hass.services.async_call = slow
        sending = asyncio.ensure_future(self.send("discovery"))
        await asyncio.sleep(0)
        former.close()
        following = await self.opened()
        ends.set()
        self.assertTrue(await sending, "the send itself went well")
        await self.advance(2)
        self.assertEqual((following.last, self.stored(KEY)), (None, None))

    async def test_a_result_wins_over_what_was_being_read_whichever_ends_first(self):
        stored = {"at": 1_700_000_000.0, "purpose": "group", "outcome": "delivered"}
        for before in (True, False):
            with self.subTest(read_first=before):
                log, ends = DeliveryLog(self.hass), asyncio.Event()

                async def read(ends=ends):
                    await ends.wait()
                    return stored

                with patch.object(log.store, "async_load", read):
                    reading = asyncio.ensure_future(log.open())
                    await asyncio.sleep(0)
                    if before:
                        ends.set()
                        await reading
                        self.assertEqual(log.last, stored)
                    log.note("absence", "failed")
                    ends.set()
                    await reading
                self.assertEqual((log.last["purpose"], log.last["outcome"]), ("absence", "failed"))
                await self.advance(2)
                self.assertEqual(self.stored(KEY)["purpose"], "absence")

    async def test_a_removal_during_the_read_brings_nothing_back(self):
        log, ends = DeliveryLog(self.hass), asyncio.Event()

        async def read():
            await ends.wait()
            return {"at": 1_700_000_000.0, "purpose": "group", "outcome": "delivered"}

        with patch.object(log.store, "async_load", read):
            reading = asyncio.ensure_future(log.open())
            await asyncio.sleep(0)
            log.close()
            await remove_deliveries(self.hass)
            ends.set()
            await reading
        self.assertEqual((log.last, self.hass.data.get(DELIVERIES)), (None, None))

    async def test_what_cannot_be_a_record_is_no_success(self):
        good = {"at": 1_700_000_000.0, "purpose": "group", "outcome": "delivered"}
        damaged = ([], "text", 3, {**good, "at": "yesterday"}, {**good, "at": float("nan")}, {**good, "at": 9e12}, {**good, "at": True},
                   {**good, "outcome": "fine"}, {**good, "outcome": ["delivered"]}, {**good, "purpose": None}, {"outcome": "delivered"})
        for stored in damaged:
            with self.subTest(stored=stored):
                log = DeliveryLog(self.hass)
                with patch.object(log.store, "async_load", AsyncMock(return_value=stored)):
                    await log.open()
                self.assertIsNone(log.last)
        log = DeliveryLog(self.hass)
        with patch.object(log.store, "async_load", AsyncMock(side_effect=HomeAssistantError("synthetic private text"))), \
                self.assertLogs(delivery_log._LOGGER, "WARNING") as logs:
            await log.open()
        self.assertIsNone(log.last)
        self.assertNotIn("private", logs.output[0])
        log.note("absence", "delivered")
        self.assertEqual(log.last["outcome"], "delivered", "the next send is told all the same")

    def recipients(self, **answers):
        """Recipients that answer each in its way: None accepts, an exception refuses, ``gone`` has no entity, ``away`` is unavailable."""
        self.hass.states.get.side_effect = lambda target: {"gone": None, "away": Obj(state="unavailable", attributes={})}.get(
            answers.get(target.split(".")[1]), Obj(state="unknown", attributes={}))

        async def call(_domain, _service, _data, *, target, blocking):
            answer = answers[target["entity_id"][0].split(".")[1]]
            if answer == "silent":
                await asyncio.Event().wait()
            if answer:
                raise answer

        self.hass.services.async_call = AsyncMock(side_effect=call)
        return ["notify." + name for name in answers]

    async def test_a_partial_test_reads_the_same_whoever_answers_first(self):
        log = await self.opened()
        refused = HomeAssistantError("synthetic private text")
        expected = {"notify.alpha": "failed", "notify.bravo": "delivered"}
        for names in (("alpha", "bravo"), ("bravo", "alpha")):
            with self.subTest(first=names[0]), self.assertLogs(notifications._LOGGER, "INFO") as logs:
                answers = {"alpha": refused, "bravo": None}
                test = await notifications.send_test(self.hass, self.recipients(**{name: answers[name] for name in names}), "Test")
                self.assertEqual((test["results"], log.test), (expected, test))
                self.assertIn("recipients=2, accepted=1", logs.output[-1])
                self.assertNotIn("private", "".join(logs.output))
                self.assertNotIn("persistent", "".join(logs.output), "a test has no fallback, and the log names none")
        await self.advance(2)
        log.close()
        self.assertEqual((await self.opened()).test["results"], expected, "the same detail once opened again")

    async def test_each_recipient_says_its_own_end_and_nobody_holds_the_others(self):
        await self.opened()
        with patch.object(notifications, "NOTIFY_TIMEOUT_SECONDS", 0.01), self.assertLogs(notifications._LOGGER, "WARNING") as logs:
            test = await notifications.send_test(self.hass, self.recipients(
                good=None, silent="silent", broken=ValueError("synthetic private text"), gone="gone", away="away"), "Test")
        self.assertEqual(list(test["results"].values()), ["delivered", "timeout", "failed", "unavailable", "unavailable"])
        self.assertNotIn("private", "".join(logs.output))
        self.assertEqual(self.hass.services.async_call.await_count, 3, "nothing is asked of a recipient that is not there")

    async def test_a_test_and_an_automatic_send_keep_their_own_outcome(self):
        log = await self.opened()
        self.recipients(demo=None)
        await self.send("absence")
        automatic = log.last
        with self.assertLogs(notifications._LOGGER, "WARNING"):
            await notifications.send_test(self.hass, self.recipients(demo=HomeAssistantError()), "Test")
        self.assertEqual((log.last, log.latest()["outcome"], log.latest()["purpose"]), (automatic, "failed", "test"))
        self.recipients(demo=None)
        await self.send("group")
        self.assertEqual((log.test["results"], log.latest()["purpose"]), ({"notify.demo": "failed"}, "group"))
        await self.advance(2)
        log.close()
        following = await self.opened()
        self.assertEqual((following.last, following.test), (log.last, log.test))

    async def test_what_an_earlier_version_kept_and_what_is_damaged(self):
        test = {"at": 1_700_000_000.0, "results": {"notify.demo": "delivered"}}
        automatic = {"at": 1_700_000_000.0, "purpose": "group", "outcome": "failed"}
        cases = (({**automatic, "purpose": "test"}, None, None), (automatic, automatic, None), ({"test": test}, None, test),
                 ({**automatic, "test": test}, automatic, test), ({**automatic, "test": {**test, "at": "yesterday"}}, automatic, None),
                 ({**automatic, "test": []}, automatic, None), ({**automatic, "at": None, "test": test}, None, test),
                 ({"test": {**test, "results": {**test["results"], "notify.other": ["delivered"]}}}, None, test), ({}, None, None))
        for stored, last, tested in cases:
            with self.subTest(stored=stored):
                log = DeliveryLog(self.hass)
                with patch.object(log.store, "async_load", AsyncMock(return_value=stored)):
                    await log.open()
                self.assertEqual((log.last, log.test), (last, tested))

    async def test_the_record_survives_a_restart(self):
        log = await self.opened()
        await self.send()
        await self.advance(2)
        self.assertFalse(log.pending)
        log.close()
        self.assertEqual((await self.opened()).last, log.last)
