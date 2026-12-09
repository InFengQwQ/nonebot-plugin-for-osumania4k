"""统一的谱面容器扫描。

把 .zip / .osz / .mcz（以及被改名的同内容文件）统一当作压缩包处理，递归
遍历包内目录，收集 `.osu`、`.mc` 和 rmstZ 支持的谱面格式。

对压缩炸弹做了条目数 / 解压体积 / 嵌套层数限制。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from . import malody
from .osu_source import (
    OSU_MAGIC,
    BeatmapFile,
    ChartData,
    OsuSourceError,
    decode_osu_text,
)
from .rhythm import (
    MAX_RMSTZ_FILE_BYTES,
    RhythmConversionError,
    SUPPORTED_CHART_SUFFIXES,
)

logger = logging.getLogger(__name__)

MAX_DEPTH = 4
MAX_ENTRIES = 20000
MAX_UNCOMPRESSED_BYTES = 2 * 1024 ** 3  # 2 GB

_ZIP_SUFFIXES = {".zip", ".osz", ".mcz"}
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".gif"}
ChartConverter = Callable[
    [str, ChartData, int | None], Awaitable[list[BeatmapFile]]
]


def is_zip(data: ChartData) -> bool:
    """按文件头判断是否为 zip 容器（.osz / .mcz / .zip 都是）。"""
    return data[:2] == b"PK"


class _Budget:
    """压缩包扫描预算，防止深层嵌套 / 压缩炸弹。"""

    def __init__(self) -> None:
        self.entries = 0
        self.size = 0
        self.exhausted = False

    def take(self, size: int) -> bool:
        if self.exhausted:
            return False
        self.entries += 1
        self.size += max(0, size)
        if self.entries > MAX_ENTRIES or self.size > MAX_UNCOMPRESSED_BYTES:
            self.exhausted = True
            return False
        return True


async def collect(
    data: ChartData,
    filename: str,
    *,
    converter: ChartConverter | None = None,
    max_charts: int | None = None,
) -> list[BeatmapFile]:
    """把任意谱面文件/容器统一解析为 BeatmapFile 列表。

    支持 .osu、.mc、rmstZ 谱面格式，以及 .zip / .osz / .mcz（含嵌套）。
    """
    suffix = Path(filename).suffix.lower()

    if is_zip(data):
        return await collect_from_zip(
            data,
            filename,
            converter=converter,
            max_charts=max_charts,
        )

    if suffix == ".mc" or malody.is_malody_payload(data):
        chart = malody.read_malody_chart(data, filename)
        beatmaps = [_chart_to_beatmap(chart, filename)]
        _check_chart_limit(beatmaps, max_charts, source_name=filename)
        return beatmaps

    if suffix in SUPPORTED_CHART_SUFFIXES:
        return await _convert_rhythm_chart(data, filename, converter, max_charts)

    text = decode_osu_text(data)
    if text.lstrip().startswith(OSU_MAGIC):
        beatmaps = [BeatmapFile(filename=filename, text=text)]
        _check_chart_limit(beatmaps, max_charts, source_name=filename)
        return beatmaps

    raise OsuSourceError(f"{filename} 不是有效的受支持谱面或压缩包。")


async def collect_from_zip(
    data: ChartData,
    source_name: str,
    *,
    converter: ChartConverter | None = None,
    max_charts: int | None = None,
) -> list[BeatmapFile]:
    """递归扫描压缩包，返回其中所有可分析的谱面。"""
    results: list[BeatmapFile] = []
    seen: set[str] = set()
    budget = _Budget()
    try:
        await _scan(data, source_name, 0, budget, results, seen, converter, max_charts)
    except zipfile.BadZipFile as exc:
        raise OsuSourceError(f"{source_name} 不是有效的压缩包。") from exc

    if not results:
        raise OsuSourceError(f"{source_name} 内没有找到可识别的谱面文件。")

    logger.info(
        "  %s：扫描完成，共 %d 张谱面（检查 %d 个条目）",
        source_name, len(results), budget.entries,
    )
    return results


async def _scan(
    data: bytes,
    label: str,
    depth: int,
    budget: _Budget,
    results: list[BeatmapFile],
    seen: set[str],
    converter: ChartConverter | None,
    max_charts: int | None,
) -> None:
    if depth > MAX_DEPTH:
        logger.warning("  %s：嵌套层数超过 %d，已跳过", label, MAX_DEPTH)
        return

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [
            info
            for info in archive.infolist()
            if not info.is_dir() and not info.filename.startswith("__MACOSX")
        ]

        # 包内最大的图片作为兜底背景（按目录就近取更好，这里保持简单）
        images = [info for info in entries if Path(info.filename).suffix.lower() in _IMAGE_SUFFIXES]
        images.sort(key=lambda info: info.file_size, reverse=True)
        fallback_background = archive.read(images[0].filename) if images else None

        for info in entries:
            name = info.filename
            if not budget.take(info.file_size):
                logger.warning("  %s：条目过多或解压体积过大，停止扫描", label)
                return

            suffix = Path(name).suffix.lower()

            if suffix in _ZIP_SUFFIXES:
                await _recurse(
                    archive,
                    name,
                    label,
                    depth,
                    budget,
                    results,
                    seen,
                    converter,
                    max_charts,
                )
                continue

            if suffix == ".osu":
                text = decode_osu_text(archive.read(name))
                if not text.lstrip().startswith(OSU_MAGIC):
                    logger.warning("  %s/%s：不是有效的 .osu，已跳过", label, name)
                    continue
                _append_valid(results, seen, text, fallback_background, Path(name).name)
                _check_chart_limit(results, max_charts, source_name=label)
                continue

            if suffix == ".mc":
                _collect_mc(archive, info, entries, label, fallback_background, results, seen)
                _check_chart_limit(results, max_charts, source_name=label)
                continue

            if suffix in SUPPORTED_CHART_SUFFIXES:
                await _collect_rhythm_chart(
                    archive,
                    info,
                    label,
                    fallback_background,
                    results,
                    seen,
                    converter,
                    max_charts,
                )
                _check_chart_limit(results, max_charts, source_name=label)
                continue

            # 扩展名不认识：可能是被改名的容器，嗅探文件头
            if suffix not in _IMAGE_SUFFIXES and _looks_like_zip(archive, name):
                await _recurse(
                    archive,
                    name,
                    label,
                    depth,
                    budget,
                    results,
                    seen,
                    converter,
                    max_charts,
                )


async def _recurse(
    archive: zipfile.ZipFile,
    name: str,
    label: str,
    depth: int,
    budget: _Budget,
    results: list[BeatmapFile],
    seen: set[str],
    converter: ChartConverter | None,
    max_charts: int | None,
) -> None:
    try:
        nested = archive.read(name)
    except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
        logger.warning("  %s/%s：读取失败，已跳过（%s）", label, name, exc)
        return
    if not is_zip(nested):
        logger.warning("  %s/%s：不是有效的压缩包，已跳过", label, name)
        return
    await _scan(
        nested,
        f"{label}/{name}",
        depth + 1,
        budget,
        results,
        seen,
        converter,
        max_charts,
    )


def _looks_like_zip(archive: zipfile.ZipFile, name: str) -> bool:
    try:
        with archive.open(name) as handle:
            return handle.read(2) == b"PK"
    except (RuntimeError, zipfile.BadZipFile, OSError):
        return False


def _collect_mc(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    entries: list[zipfile.ZipInfo],
    label: str,
    fallback_background: bytes | None,
    results: list[BeatmapFile],
    seen: set[str],
) -> None:
    name = info.filename
    raw = archive.read(name)
    try:
        mc = json.loads(decode_osu_text(raw))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.warning("  %s/%s：Malody JSON 解析失败，已跳过（%s）", label, name, exc)
        return
    if not isinstance(mc, dict):
        logger.warning("  %s/%s：不是有效的 Malody 谱面，已跳过", label, name)
        return

    background_name = malody.background_name_of(mc)
    background = _read_image(archive, entries, background_name) or fallback_background
    chart = malody.convert_mc(
        mc,
        audio_name=malody.pick_audio_name(mc),
        background_name=background_name if background else "",
    )
    chart_file = _chart_to_beatmap(chart, name, background)
    if chart.ok:
        _append_valid(results, seen, chart_file.text, background, name, extra=chart_file)
        return
    results.append(chart_file)


async def _collect_rhythm_chart(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    label: str,
    fallback_background: bytes | None,
    results: list[BeatmapFile],
    seen: set[str],
    converter: ChartConverter | None,
    max_charts: int | None,
) -> None:
    name = info.filename
    if info.file_size > MAX_RMSTZ_FILE_BYTES:
        results.append(
            BeatmapFile(
                filename=Path(name).name,
                text="",
                name=Path(name).stem,
                error="谱面文件超过 rmstZ 的 1 GiB 输入上限。",
            )
        )
        return
    raw = await asyncio.to_thread(archive.read, name)
    await _append_rhythm_chart(
        raw,
        name,
        label,
        fallback_background,
        results,
        seen,
        converter,
        max_charts,
    )


async def _append_rhythm_chart(
    raw: ChartData,
    filename: str,
    label: str,
    fallback_background: bytes | None,
    results: list[BeatmapFile],
    seen: set[str],
    converter: ChartConverter | None,
    max_charts: int | None,
) -> None:
    try:
        if converter is None:
            raise RhythmConversionError("rmstZ 转换器尚未初始化。")
        remaining_charts = (
            None if max_charts is None else max_charts - len(results)
        )
        if remaining_charts is not None and remaining_charts <= 0:
            raise OsuSourceError(
                f"{label} 包含的谱面超过单次处理上限 {max_charts} 张。"
            )
        charts = await converter(filename, raw, remaining_charts)
    except RhythmConversionError as exc:
        logger.warning("  %s/%s：谱面转换失败，已保留错误结果（%s）", label, filename, exc)
        results.append(
            BeatmapFile(
                filename=Path(filename).name,
                text="",
                name=Path(filename).stem,
                error=str(exc),
            )
        )
        _check_chart_limit(results, max_charts, source_name=label)
        return

    for chart in charts:
        if chart.error:
            results.append(chart)
            _check_chart_limit(results, max_charts, source_name=label)
            continue
        chart.background = chart.background or fallback_background
        _append_valid(
            results,
            seen,
            chart.text,
            chart.background,
            chart.filename,
            extra=chart,
        )
        _check_chart_limit(results, max_charts, source_name=label)


async def _convert_rhythm_chart(
    data: ChartData,
    filename: str,
    converter: ChartConverter | None,
    max_charts: int | None,
) -> list[BeatmapFile]:
    results: list[BeatmapFile] = []
    await _append_rhythm_chart(
        data,
        filename,
        filename,
        None,
        results,
        set(),
        converter,
        max_charts,
    )
    return results


def _check_chart_limit(
    beatmaps: list[BeatmapFile],
    max_charts: int | None,
    *,
    source_name: str,
) -> None:
    if max_charts is not None and len(beatmaps) > max_charts:
        raise OsuSourceError(
            f"{source_name} 包含的谱面超过单次处理上限 {max_charts} 张。"
        )


def _read_image(
    archive: zipfile.ZipFile, entries: list[zipfile.ZipInfo], wanted: str
) -> bytes | None:
    if not wanted:
        return None
    target = Path(wanted).name.lower()
    for info in entries:
        if Path(info.filename).name.lower() == target:
            try:
                return archive.read(info.filename)
            except (RuntimeError, zipfile.BadZipFile, OSError):
                return None
    return None


def _append_valid(
    results: list[BeatmapFile],
    seen: set[str],
    osu_text: str,
    background: bytes | None,
    filename: str,
    *,
    extra: BeatmapFile | None = None,
) -> None:
    """按谱面文本去重后追加（同一谱面包里重复的谱面只保留一份）。"""
    key = hashlib.sha256(osu_text.replace("\r\n", "\n").encode("utf-8")).hexdigest()
    if key in seen:
        logger.info("  %s：重复谱面，已合并", filename)
        return
    seen.add(key)

    if extra is not None:
        extra.background = background
        results.append(extra)
    else:
        results.append(BeatmapFile(filename=filename, text=osu_text, background=background))


def _chart_to_beatmap(
    chart: malody.ConvertedChart, filename: str, background: bytes | None = None
) -> BeatmapFile:
    if chart.ok:
        return BeatmapFile(
            filename=Path(filename).name,
            text=chart.osu_text,
            background=background,
            name=chart.display_name,
        )
    return BeatmapFile(
        filename=Path(filename).name,
        text="",
        name=chart.display_name,
        error=chart.error,
    )
