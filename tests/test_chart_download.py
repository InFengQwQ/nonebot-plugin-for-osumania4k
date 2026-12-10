import unittest
from types import SimpleNamespace

import nonebot

try:
    nonebot.get_driver()
except ValueError:
    nonebot.init()

from nonebot_plugin_rework.osu_source import OsuSourceError
from nonebot_plugin_rework.service import ReworkService


class FakeContent:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def iter_chunked(self, _chunk_size: int):
        for chunk in self.chunks:
            yield chunk


class FakeResponse:
    status = 200
    content_length = None

    def __init__(self, chunks: list[bytes]) -> None:
        self.content = FakeContent(chunks)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class FakeSession:
    def __init__(self, chunks: list[bytes]) -> None:
        self.response = FakeResponse(chunks)

    def get(self, _url: str, **_kwargs):
        return self.response


class ChartDownloadTests(unittest.IsolatedAsyncioTestCase):
    def make_service(self, chunks: list[bytes]) -> ReworkService:
        service = ReworkService.__new__(ReworkService)
        service.cfg = SimpleNamespace(osu=SimpleNamespace(timeout_sec=10))
        service._session = FakeSession(chunks)
        return service

    async def test_limited_download_streams_supported_chart_bytes(self):
        service = self.make_service([b"1234", b"5678"])

        data = await service._download("https://example.test/chart.tja", max_bytes=8)

        self.assertEqual(data, bytearray(b"12345678"))

    async def test_limited_download_stops_after_size_ceiling(self):
        service = self.make_service([b"1234", b"5678", b"more"])

        with self.assertRaisesRegex(OsuSourceError, "1 GiB"):
            await service._download("https://example.test/chart.tja", max_bytes=5)


if __name__ == "__main__":
    unittest.main()
