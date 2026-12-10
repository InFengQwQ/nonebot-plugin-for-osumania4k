import io
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock

import nonebot

try:
    nonebot.get_driver()
except ValueError:
    nonebot.init()

from nonebot_plugin_rework import archive
from nonebot_plugin_rework.osu_source import BeatmapFile, OsuSourceError


def make_osu_text(title: str) -> str:
    return (
        "osu file format v14\n"
        "[Metadata]\n"
        f"Title:{title}\n"
        "[HitObjects]\n"
    )


async def convert_chart(
    filename: str,
    _data: bytes,
    _max_charts: int | None = None,
) -> list[BeatmapFile]:
    chart_name = f"{Path(filename).stem}.osu"
    return [
        BeatmapFile(
            filename=chart_name,
            text=make_osu_text(filename),
            name=filename,
        )
    ]


class RhythmArchiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_standalone_rmstz_chart_is_converted(self):
        charts = await archive.collect(
            b"TITLE:Test\n#START\n1000\n#END\n",
            "chart.tja",
            converter=convert_chart,
        )

        self.assertEqual(len(charts), 1)
        self.assertEqual(charts[0].filename, "chart.osu")
        self.assertEqual(charts[0].name, "chart.tja")
        self.assertTrue(charts[0].text.startswith("osu file format"))

    async def test_zip_scan_converts_rmstz_chart_and_keeps_osu_chart(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as packed:
            packed.writestr("folder/chart.tja", b"chart")
            packed.writestr("native.osu", make_osu_text("Native"))

        charts = await archive.collect_from_zip(
            buffer.getvalue(),
            "maps.zip",
            converter=convert_chart,
        )

        self.assertEqual(len(charts), 2)
        self.assertEqual(
            {chart.filename for chart in charts},
            {"chart.osu", "native.osu"},
        )

    async def test_zip_scan_stops_when_converted_chart_limit_is_exceeded(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as packed:
            packed.writestr("first.tja", b"first")
            packed.writestr("second.tja", b"second")
            packed.writestr("third.tja", b"third")
        converter = AsyncMock(side_effect=convert_chart)

        with self.assertRaisesRegex(OsuSourceError, "超过单次处理上限 1 张"):
            await archive.collect_from_zip(
                buffer.getvalue(),
                "maps.zip",
                converter=converter,
                max_charts=1,
            )

        self.assertEqual(converter.await_count, 1)


if __name__ == "__main__":
    unittest.main()
