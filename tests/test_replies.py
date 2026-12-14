import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from app import webhook
from app.style import Style

CONTACT = {"id": 1, "wa_number": "911", "name": "Rahul", "whitelisted": True}


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        webhook._tasks.clear(), webhook._bursts.clear(), webhook._sending.clear()
        self.mocks = {}
        defaults = {
            "is_paused": False, "get_contact_by_number": CONTACT, "owner_is_active": False,
            "hourly_reply_count": 0, "daily_reply_count": 0, "fetch_history": [], "get_reply_language": "english",
            "save_message": 1, "log_escalation": None, "set_paused": None, "last_message": None,
            "add_style_sample": True, "get_or_create_contact": CONTACT,
            "build_style": Style("", ["nah lazy today"]),
        }
        for name, value in defaults.items():
            self.mock(webhook, name, value)
        self.mock(webhook.chains, "draft_reply", "not much, you?")
        self.mock(webhook.chains, "is_safe", True)
        self.mock(webhook.waha, "send_text", True)
        self.mock(webhook.waha, "notify_owner", None)
        patcher = patch.object(webhook, "REPLY_WAIT_SECONDS", 0.02)
        patcher.start()
        self.addCleanup(patcher.stop)

    def mock(self, target, name, value):
        patcher = patch.object(target, name, AsyncMock(return_value=value))
        self.mocks[name] = patcher.start()
        self.addCleanup(patcher.stop)

    async def receive(self, text, **extra):
        await webhook.handle_incoming({"from": "911@c.us", "timestamp": time.time(), **extra}, text)

    async def test_burst_gets_one_reply(self):
        await self.receive("hey")
        await self.receive("what's up")
        await asyncio.sleep(0.1)
        self.mocks["send_text"].assert_awaited_once_with("911", "not much, you?")
        self.assertEqual(self.mocks["draft_reply"].await_args.args[0], "hey\nwhat's up")
        self.assertEqual((webhook._tasks, webhook._bursts), ({}, {}))

    async def test_message_during_sending_gets_its_own_reply(self):
        async def slow_send(*_):
            await asyncio.sleep(0.06)
            return True
        self.mocks["send_text"].side_effect = slow_send
        await self.receive("first")
        await asyncio.sleep(0.05)
        await self.receive("second")
        await asyncio.sleep(0.25)
        self.assertEqual([c.args[0] for c in self.mocks["draft_reply"].await_args_list], ["first", "second"])
        self.assertEqual(self.mocks["send_text"].await_count, 2)

    async def test_pausing_while_drafting_stops_the_reply(self):
        self.mocks["is_paused"].side_effect = [False, True]
        await self.receive("hey")
        await asyncio.sleep(0.1)
        self.mocks["draft_reply"].assert_awaited_once()
        self.mocks["send_text"].assert_not_awaited()

    async def test_no_reply_when_not_allowed_limited_or_old(self):
        await self.receive("hey", timestamp=time.time() - 9999)
        self.mocks["hourly_reply_count"].return_value = 999
        await self.receive("hey")
        await asyncio.sleep(0.1)
        self.mocks["hourly_reply_count"].return_value = 0
        self.mocks["get_contact_by_number"].return_value = {**CONTACT, "whitelisted": False}
        await self.receive("hey")
        await asyncio.sleep(0.1)
        self.mocks["draft_reply"].assert_not_awaited()

    async def test_unsafe_or_failed_check_goes_to_the_owner(self):
        self.mocks["is_safe"].return_value = False
        await self.receive("hey")
        await asyncio.sleep(0.1)
        self.mocks["is_safe"].side_effect = RuntimeError("down")
        await self.receive("hey")
        await asyncio.sleep(0.1)
        self.mocks["send_text"].assert_not_awaited()
        self.assertEqual(self.mocks["log_escalation"].await_count, 2)

    async def test_copied_example_is_redrafted(self):
        self.mocks["draft_reply"].side_effect = ["nah lazy today", "sounds fun"]  # draft, then redraft
        await self.receive("hey")
        await asyncio.sleep(0.1)
        self.mocks["send_text"].assert_awaited_once_with("911", "sounds fun")

    async def test_owner_typing_is_recognised_on_the_gows_engine(self):
        await self.receive("hey")
        await webhook.handle_own_message({"from": "911@c.us", "to": None, "source": "app"}, "yo")
        await asyncio.sleep(0.1)
        self.mocks["draft_reply"].assert_not_awaited()

    async def test_echo_of_the_bot_is_not_the_owner(self):
        await webhook.handle_own_message({"from": "911@c.us", "to": None, "source": "api"}, "yo")
        with patch.object(webhook.waha, "was_sent_by_bot", return_value=True):
            await webhook.handle_own_message({"from": "911@c.us", "to": None}, "yo")
        self.mocks["save_message"].assert_not_awaited()

    async def test_owner_typing_cancels_the_reply_and_teaches_style(self):
        await self.receive("gym?")
        self.mocks["last_message"].return_value = {"role": "user", "content": "gym?"}
        await webhook.handle_own_message({"to": "911@c.us", "source": "app"}, "nah man")
        await asyncio.sleep(0.1)
        self.mocks["draft_reply"].assert_not_awaited()
        self.mocks["add_style_sample"].assert_awaited_once_with(1, "gym?", "nah man")

    async def test_kill_switch_from_own_phone(self):
        await self.receive("hey")
        await webhook.handle_own_message({"to": "910@c.us", "source": "app"}, " pause_bot ")
        await asyncio.sleep(0.1)
        self.mocks["set_paused"].assert_awaited_once_with(True)
        self.mocks["draft_reply"].assert_not_awaited()

    async def test_groups_and_status_are_ignored(self):
        for chat in ("123@g.us", "status@broadcast", "1@newsletter"):
            await self.receive("hey", **{"from": chat})
        self.mocks["get_contact_by_number"].assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
