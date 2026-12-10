import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import nonebot

nonebot.init()

from nonebot_plugin_rework.osu_source import BeatmapFile
from nonebot_plugin_rework.service import Command, ReworkService


def make_service(*, send_as_forward: bool) -> ReworkService:
    service = ReworkService.__new__(ReworkService)
    service.cfg = SimpleNamespace(
        output=SimpleNamespace(
            send_as_forward=send_as_forward,
            forward_name="Rework",
        )
    )
    return service


def make_event():
    return SimpleNamespace(
        user_id=12345,
        sender=SimpleNamespace(card="", nickname="tester"),
    )


def make_failed_charts(count: int) -> list[BeatmapFile]:
    return [
        BeatmapFile(
            filename=f"chart-{index}.osu",
            text="",
            error="unsupported chart",
        )
        for index in range(count)
    ]


class ReworkServiceSendingTests(unittest.IsolatedAsyncioTestCase):
    @patch("nonebot_plugin_rework.service.render_error_card", return_value=b"png")
    async def test_more_than_two_results_use_one_forward_message(self, _render):
        service = make_service(send_as_forward=True)
        bot = SimpleNamespace(send=AsyncMock(), call_api=AsyncMock())

        await service._render_and_send(
            bot,
            make_event(),
            make_failed_charts(4),
            "#test",
            Command(kind="reply"),
        )

        bot.call_api.assert_awaited_once()
        action, params = bot.call_api.await_args.args[0], bot.call_api.await_args.kwargs
        self.assertEqual(action, "send_private_forward_msg")
        self.assertEqual(len(params["messages"]), 4)
        bot.send.assert_not_awaited()

    @patch("nonebot_plugin_rework.service.render_error_card", return_value=b"png")
    async def test_more_than_two_results_without_forward_use_one_message(self, _render):
        service = make_service(send_as_forward=False)
        bot = SimpleNamespace(send=AsyncMock(), call_api=AsyncMock())

        await service._render_and_send(
            bot,
            make_event(),
            make_failed_charts(4),
            "#test",
            Command(kind="reply"),
        )

        bot.call_api.assert_not_awaited()
        bot.send.assert_awaited_once()
        message = bot.send.await_args.args[1]
        self.assertEqual(len(message), 4)

    @patch("nonebot_plugin_rework.service.render_error_card", return_value=b"png")
    async def test_forward_failure_falls_back_to_one_message(self, _render):
        service = make_service(send_as_forward=True)
        bot = SimpleNamespace(
            send=AsyncMock(),
            call_api=AsyncMock(side_effect=RuntimeError("forward unavailable")),
        )

        await service._render_and_send(
            bot,
            make_event(),
            make_failed_charts(4),
            "#test",
            Command(kind="reply"),
        )

        self.assertEqual(bot.call_api.await_count, 2)
        bot.send.assert_awaited_once()
        message = bot.send.await_args.args[1]
        self.assertEqual(len(message), 4)


if __name__ == "__main__":
    unittest.main()
