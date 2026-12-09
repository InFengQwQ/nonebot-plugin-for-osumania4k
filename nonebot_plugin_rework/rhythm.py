"""rmstZ chart parsing and conversion to osu!mania."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .osu_source import BeatmapFile, ChartData, OSU_MAGIC

RMSTZ_PAGE = Path(__file__).with_name("rmstz") / "index.html"
MAX_RMSTZ_FILE_BYTES = 0x3FFFFFFF

SUPPORTED_CHART_SUFFIXES = frozenset(
    {
        ".vos",
        ".vow",
        ".1",
        ".bms",
        ".bme",
        ".bml",
        ".pms",
        ".dtx",
        ".msd",
        ".ssq",
        ".sm",
        ".sma",
        ".ssc",
        ".sdf",
        ".dwi",
        ".pt",
        ".ksf",
        ".ucs",
        ".dance",
        ".tja",
        ".ojn",
        ".xml",
        ".vox",
        ".ksh",
        ".imd",
        ".mde",
        ".txt",
        ".json",
        ".mid",
        ".aff",
        ".drb",
        ".mmg",
        ".mst",
    }
)


class RhythmConversionError(RuntimeError):
    """A supported chart could not be converted by the bundled rmstZ parser."""


_CONVERT_CHART_JS = r"""
async ({ filename, token, maxCharts, o2jamBaseBpm }) => {
  const response = await fetch("/rework/conversion-input", {
    cache: "no-store",
    headers: { "X-Rework-Conversion-Token": token },
  });
  if (!response.ok) {
    return { error: "读取待转换谱面失败。" };
  }
  const buffer = new Uint8Array(await response.arrayBuffer());

  try {
    window.Data = null;
    window.Info = null;
    window.Assign = {};
    document.getElementById("selectMst").value = "log";

    const input = new FileInfo(filename, buffer);
    if (input.ext === "txt" && input.type === "o2jam") {
      if (!Number.isFinite(o2jamBaseBpm) || o2jamBaseBpm <= 0) {
        return { error: "O2Jam .txt 谱面需要配置 REWORK_O2JAM_BASE_BPM。" };
      }
      window.Info = input;
      window.Assign = { BaseBPM: o2jamBaseBpm };
      await NewMst();
    } else {
      await ReadBuffer([{ name: filename, buffer }]);
    }

    if (!window.Data || !Data.IsValid) {
      return { error: "rmstZ 未能识别该谱面。" };
    }

    const names = Data.GetValue("nameList") || [];
    if (names.length === 0) {
      return { error: "该文件中没有可转换的谱面。" };
    }
    if (maxCharts !== null && names.length > maxCharts) {
      return { error: `该文件包含 ${names.length} 张谱面，剩余处理上限为 ${maxCharts} 张。` };
    }

    document.getElementById("selectMst").value = "osu";
    document.getElementById("selectMstosu").value = "mania";

    const charts = [];
    for (let index = 0; index < names.length; index += 1) {
      const text = Data.ToText([index], "osu", "mania");
      if (typeof text === "string" && text.trim().startsWith("osu file format")) {
        charts.push({ name: String(names[index]), text });
      }
    }

    if (charts.length === 0) {
      return { error: "rmstZ 没有生成有效的 osu!mania 谱面。" };
    }
    return { charts };
  } finally {
    window.Data = null;
    window.Info = null;
    window.Assign = {};
  }
}
"""


async def convert_to_osu_mania(
    page: Any,
    filename: str,
    data: ChartData,
    token: str,
    max_charts: int | None,
    o2jam_base_bpm: float | None,
) -> list[BeatmapFile]:
    """Convert one rmstZ-supported chart file into one or more osu!mania charts."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_CHART_SUFFIXES:
        raise RhythmConversionError(f"不支持的谱面格式：{suffix or filename}")
    if len(data) > MAX_RMSTZ_FILE_BYTES:
        raise RhythmConversionError("谱面文件超过 rmstZ 的 1 GiB 输入上限。")

    try:
        result = await page.evaluate(
            _CONVERT_CHART_JS,
            {
                "filename": Path(filename).name,
                "token": token,
                "maxCharts": max_charts,
                "o2jamBaseBpm": o2jam_base_bpm,
            },
        )
    except Exception as exc:  # noqa: BLE001
        raise RhythmConversionError(f"{filename} 转换失败：{exc}") from exc

    if isinstance(result, dict) and result.get("error"):
        raise RhythmConversionError(f"{filename}：{result['error']}")

    charts = result.get("charts") if isinstance(result, dict) else None
    if not isinstance(charts, list):
        raise RhythmConversionError(f"{filename}：rmstZ 返回了无效的转换结果。")

    converted: list[BeatmapFile] = []
    for index, chart in enumerate(charts, start=1):
        text = chart.get("text") if isinstance(chart, dict) else None
        if not isinstance(text, str) or not text.lstrip().startswith(OSU_MAGIC):
            continue
        name = str(chart.get("name") or Path(filename).stem)
        output_name = f"{Path(filename).stem}_{index}.osu"
        converted.append(BeatmapFile(filename=output_name, text=text, name=name))

    if not converted:
        raise RhythmConversionError(f"{filename}：rmstZ 没有生成有效的 osu!mania 谱面。")
    return converted
