"""离屏渲染：用本地静态服务 + 无头浏览器复现 tosu 插件的分析卡片并截图。

原理
----
ManiaMapAnalyser 是 tosu 的前端插件：页面加载后会直接向
``http://<socketHost>/files/beatmap/file`` 取 .osu 原文并分析渲染，不依赖
tosu 的 WebSocket（断连只会后台重试）。因此我们：

1. 用本地 HTTP 服务把插件目录当作站点根目录托管；
2. 拦截 ``/files/beatmap/file`` 返回目标谱面文本、``/settings.json`` 返回
   注入过覆盖项的设置；
3. 用无头浏览器打开 ``index.html``，等卡片渲染完成后对 ``.main-card`` 截图。

设置覆盖项对应需求方给出的插件设置截图（Modules Customization /
Theme & Effects / Functionality Options）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import tempfile
import threading
import sys
import time
import types
from dataclasses import dataclass
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .config import RenderConfig
from .osu_source import BeatmapFile, ChartData
from .rhythm import (
    MAX_RMSTZ_FILE_BYTES,
    RMSTZ_PAGE,
    RhythmConversionError,
    convert_to_osu_mania,
)

logger = logging.getLogger(__name__)

# 与需求方截图一致的插件设置（uniqueID -> value）。
# 除下列键外的设置沿用插件自带 settings.json。
PRESET_OVERRIDES: dict[str, Any] = {
    # Modules Customization
    "contentBar": "Pattern",              # Card Body Content
    "srText": "Fixed Density v1",         # Top-left Capsule Text
    "diffText": "Difficulty",             # Top-right Content
    "showModeTagCapsule": True,           # Map Tag Capsule
    # Theme & Effects
    "enableOsuTheme": True,               # osu!Lazer Card Theme
    "useOsuFont": True,                   # osu! Font
    "enableFloatingTriangles": True,      # Floating Triangles Animation
    "enableCoverArt": True,               # Cover Art Background
    "customBackgroundColor": "#000000",
    "enableEtternaRainbowBars": False,    # Rainbow Bars
    "enableStatusMarquee": True,          # Metadata Marquee
    "enableNumericDifficulty": True,      # Numeric Difficulty
    "enableLNDifficulty": True,           # LN Star Rating
    "reverseCardExtendDirection": False,  # Reverse Card Extension
    "cardVisibility": "Always",
    "cardOpacity": "95%",
    "cardBgBlur": "4px",
    "cardRadius": "Medium",
    # Functionality Options
    "enablePauseDetection": True,         # Pause Detection
    "VibroDetection": True,               # Vibro Detection
    "useSvDetection": False,              # SV Detection
    "display6kLevel": True,               # Show 6K Constant Rating
    "extendedEstimationRange": False,     # Extended Estimation Range
    "forceSunnyWindow": True,             # Improve Sunny LN Estimation
    "enableAnalyzeLN": True,              # Analyze LN Parts（HB/LN/RC/Mix 胶囊）
    "pauseDetectionThreshold": "500",
    "estimatorAlgorithm": "Mixed",        # Estimator Algorithm
    "etternaVersion": "0.72.3",           # Global Etterna Version
    "companellaEtternaVersion": "0.74.0",  # Companella Etterna Version
    # 离屏渲染专用：关闭联网行为，避免卡顿与外部请求
    "enableUpdateCheck": False,
    "enableTelemetry": False,
    "preset": "LastSavedPreset",          # 避免预设回写覆盖上面的设置
}

# 页面状态探针：返回星等 / 状态行 / 遮罩信息，供轮询等待与进度日志使用。
_READY_CHECK_JS = r"""
() => {
  const star = document.querySelector('#rework-star');
  const status = document.querySelector('#status');
  const overlay = document.querySelector('#card-overlay');
  const text = star ? (star.textContent || '').trim() : '';
  const overlayVisible = Boolean(overlay && !overlay.hidden);
  const statusText = status ? (status.textContent || '').trim() : '';
  return {
    ready: Boolean(star) && Boolean(status && status.classList.contains('ok')),
    overlayVisible: overlayVisible,
    // 插件内部报错（状态行以 [Error] 开头）时不再等待，直接按当前画面出图
    error: /^\s*\[error\]/i.test(statusText),
    star: text,
    status: statusText,
    overlayTitle: overlayVisible
      ? ((document.querySelector('#overlay-title') || {}).textContent || '').trim() : '',
    overlayMessage: overlayVisible
      ? ((document.querySelector('#overlay-message') || {}).textContent || '').trim() : '',
  };
}
"""


class RenderError(RuntimeError):
    """渲染失败。"""


@dataclass
class RenderState:
    """静态服务与页面共享的可变状态。"""

    osu_text: str = ""
    background: bytes | None = None
    settings_json: str = ""
    reference_metrics_json: str = "{\"sunnyRework\": null, \"sunnyEstDiff\": null, \"osuSr\": null}"
    analysis_options_json: str = "{\"speedRate\": 1, \"odFlag\": null, \"cvtFlag\": null, \"modCodes\": []}"
    conversion_input: ChartData | None = None
    conversion_token: str | None = None


def _prepare_sibling_toolkit() -> None:
    """Expose only the sibling toolkit packages needed by the reference algorithms."""
    root_path = Path(__file__).resolve().parents[2] / "nonebot_plugin_osumania_toolkit"
    packages = {
        "nonebot_plugin_osumania_toolkit": root_path,
        "nonebot_plugin_osumania_toolkit.algorithm": root_path / "algorithm",
        "nonebot_plugin_osumania_toolkit.algorithm.estimator": root_path / "algorithm" / "estimator",
        "nonebot_plugin_osumania_toolkit.algorithm.rework": root_path / "algorithm" / "rework",
        "nonebot_plugin_osumania_toolkit.parser": root_path / "parser",
        "nonebot_plugin_osumania_toolkit.data": root_path / "data",
        "nonebot_plugin_osumania_toolkit.api": root_path / "api",
    }
    if str(root_path.parent) not in sys.path:
        sys.path.insert(0, str(root_path.parent))
    for name, package_path in packages.items():
        module = sys.modules.get(name)
        if module is None:
            module = types.ModuleType(name)
            module.__package__ = name
            module.__path__ = [str(package_path)]
            sys.modules[name] = module

def _calculate_reference_metrics(
    osu_text: str,
    speed_rate: float = 1.0,
    od_flag: str | float | None = None,
    cvt_flag: str | None = None,
) -> dict[str, float | str | None]:
    """Calculate the two labels with the sibling toolkit's algorithms."""
    temporary_path: Path | None = None
    try:
        _prepare_sibling_toolkit()
        try:
            from nonebot_plugin_osumania_toolkit.algorithm.estimator.sunny import estimate_sunny_result
            from nonebot_plugin_osumania_toolkit.algorithm.official import calculate_official_sr
        except ModuleNotFoundError:
            from src.plugins.nonebot_plugin_osumania_toolkit.algorithm.estimator.sunny import estimate_sunny_result
            from src.plugins.nonebot_plugin_osumania_toolkit.algorithm.official import calculate_official_sr

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".osu",
            delete=False,
        ) as temporary_file:
            temporary_file.write(osu_text)
            temporary_path = Path(temporary_file.name)

        sunny_star = None
        sunny_est_diff = None
        official_star = None
        try:
            sunny_result = estimate_sunny_result(str(temporary_path), speed_rate, od_flag, cvt_flag)
            sunny_star = float(sunny_result["star"])
            sunny_est_diff = str(sunny_result["estDiff"])
        except Exception as exc:  # noqa: BLE001
            logger.info("Sunny 参考段位不可用：%s", exc)
        try:
            value = float(calculate_official_sr(str(temporary_path), speed_rate))
            official_star = value if value > 0.0 else None
        except Exception as exc:  # noqa: BLE001
            logger.info("osu!mania 官方 SR 不可用：%s", exc)
        return {
            "sunnyRework": sunny_star if sunny_star == sunny_star else None,
            "sunnyEstDiff": sunny_est_diff,
            "osuSr": official_star if official_star is not None and official_star == official_star else None,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("参考插件难度计算失败：%s", exc, exc_info=True)
        return {"sunnyRework": None, "sunnyEstDiff": None, "osuSr": None}
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _image_content_type(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


class _StaticHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".wasm": "application/wasm",
        ".onnx": "application/octet-stream",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".otf": "font/otf",
        ".ttf": "font/ttf",
        ".json": "application/json",
        ".css": "text/css",
        ".svg": "image/svg+xml",
    }
    state: RenderState

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        logger.debug("static: " + fmt, *args)

    def end_headers(self) -> None:
        # 启用 cross-origin isolation，使 SharedArrayBuffer 可用（onnxruntime 多线程 wasm 依赖）
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        super().end_headers()

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        route = urlsplit(self.path).path

        if route == "/rework/conversion-input":
            token = self.headers.get("X-Rework-Conversion-Token", "")
            if (
                self.state.conversion_input is not None
                and self.state.conversion_token is not None
                and secrets.compare_digest(token, self.state.conversion_token)
            ):
                self._send_bytes(self.state.conversion_input, "application/octet-stream")
            else:
                self.send_error(404, "no conversion input")
            return

        if route.startswith("/rmstz/"):
            filename = route.removeprefix("/rmstz/")
            if filename not in {"index.html", "addin.js", "search.js"}:
                self.send_error(404, "not found")
                return
            asset = RMSTZ_PAGE.parent / filename
            try:
                body = asset.read_bytes()
            except OSError:
                self.send_error(404, "not found")
                return
            content_type = (
                "text/html; charset=utf-8"
                if filename.endswith(".html")
                else "text/javascript"
            )
            self._send_bytes(body, content_type)
            return

        if route == "/files/beatmap/file":
            self._send_bytes(self.state.osu_text.encode("utf-8"), "text/plain; charset=utf-8")
            return

        if route == "/files/beatmap/background":
            if self.state.background:
                self._send_bytes(self.state.background, _image_content_type(self.state.background))
            else:
                self.send_error(404, "no background")
            return

        if route == "/settings.json":
            self._send_bytes(self.state.settings_json.encode("utf-8"), "application/json; charset=utf-8")
            return

        if route == "/rework/reference-metrics":
            self._send_bytes(
                self.state.reference_metrics_json.encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        if route == "/rework/analysis-options":
            self._send_bytes(
                self.state.analysis_options_json.encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        return super().do_GET()


class _QuietThreadingHTTPServer(ThreadingHTTPServer):
    """浏览器中断连接（换页/关闭）时不要打印堆栈。"""

    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:  # noqa: D102
        logger.debug("静态服务连接异常（通常为浏览器提前断开）", exc_info=True)


def _ensure_port_available(host: str, port: int) -> None:
    """确认端口没有被别的进程占用。

    Windows 下 SO_REUSEADDR 允许两个进程绑定同一端口，若已有实例在跑，
    浏览器会连到那一个并取到**它的**谱面，症状是「渲染出来的是别的歌」。
    这里先探一次，冲突就直接报错，避免静默串台。
    """
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(0.5)
    try:
        in_use = probe.connect_ex((host, port)) == 0
    finally:
        probe.close()
    if in_use:
        raise RenderError(
            f"端口 {host}:{port} 已被占用：可能已有一个机器人实例在运行。\n"
            "同一个端口上跑两个实例会互相串台（渲染出别的谱面）。\n"
            "请先关闭已有实例，或在 .env 里把 REWORK_RENDER_PORT 改成其它端口。"
        )


class Renderer:
    """插件卡片离屏渲染器（进程内单例，串行渲染）。"""

    def __init__(self, cfg: RenderConfig) -> None:
        self.cfg = cfg
        self.base_url = f"http://{cfg.host}:{cfg.port}/index.html"
        self._state = RenderState(settings_json=self._build_settings())
        self._server: ThreadingHTTPServer | None = None
        self._server_thread: threading.Thread | None = None
        self._playwright: Any = None
        self._browser: Any = None
        self._page: Any = None
        self._converter_page: Any = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ 设置注入
    def _build_settings(self) -> str:
        settings_path = Path(self.cfg.plugin_dir) / "settings.json"
        data = json.loads(settings_path.read_text(encoding="utf-8"))

        # 关键：把插件的谱面来源指向我们自己的本地静态服务。
        # 若沿用默认值 localhost:24050，页面会去读本机 tosu 当前打开的谱面。
        overrides = dict(PRESET_OVERRIDES)
        overrides["wsEndpoint"] = f"{self.cfg.host}:{self.cfg.port}"

        applied: list[str] = []
        for item in data:
            uid = item.get("uniqueID")
            if uid in overrides:
                item["value"] = overrides[uid]
                applied.append(uid)
        missing = set(PRESET_OVERRIDES) - set(applied)
        if missing:
            logger.warning("以下设置项在 settings.json 中不存在，已跳过：%s", sorted(missing))
        return json.dumps(data, ensure_ascii=False, indent="\t")

    # ------------------------------------------------------------------ 生命周期
    def start_http(self) -> None:
        _ensure_port_available(self.cfg.host, self.cfg.port)
        handler_cls = type("_BoundStaticHandler", (_StaticHandler,), {"state": self._state})
        handler = partial(handler_cls, directory=str(self.cfg.plugin_dir))
        self._server = _QuietThreadingHTTPServer(
            (self.cfg.host, self.cfg.port), handler  # type: ignore[arg-type]
        )
        self._server_thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._server_thread.start()
        logger.info("静态服务已启动：http://%s:%s/", self.cfg.host, self.cfg.port)

    async def start(self) -> None:
        self.start_http()

    async def _ensure_browser(self) -> None:
        if (
            self._page is not None
            and not self._page.is_closed()
            and self._browser is not None
            and self._browser.is_connected()
        ):
            return

        await self._close_browser()
        try:
            await self._start_browser()
        except BaseException:
            # 启动途中失败或请求取消时，也要释放已创建的驱动 / 浏览器。
            await self._close_browser()
            raise

    async def convert_to_osu_mania(
        self,
        filename: str,
        data: ChartData,
        max_charts: int | None = None,
    ) -> list[BeatmapFile]:
        """Convert a non-native chart with the bundled rmstZ page."""
        if len(data) > MAX_RMSTZ_FILE_BYTES:
            raise RhythmConversionError("谱面文件超过 rmstZ 的 1 GiB 输入上限。")
        async with self._lock:
            await self._ensure_browser()
            page = self._converter_page
            if page is None or page.is_closed():
                page = await self._page.context.new_page()
                try:
                    await page.goto(
                        f"{self.base_url.rsplit('/', 1)[0]}/rmstz/index.html",
                        wait_until="load",
                        timeout=self.cfg.page_timeout_ms,
                    )
                    await page.wait_for_function(
                        "typeof ReadBuffer === 'function' && typeof Mst === 'function'",
                        timeout=self.cfg.page_timeout_ms,
                    )
                except Exception as exc:  # noqa: BLE001
                    await page.close()
                    raise RhythmConversionError(
                        f"加载 rmstZ 转换器失败：{exc}"
                    ) from exc
                self._converter_page = page
            token = secrets.token_urlsafe(32)
            self._state.conversion_input = data
            self._state.conversion_token = token
            try:
                return await convert_to_osu_mania(
                    page,
                    filename,
                    data,
                    token,
                    max_charts,
                    self.cfg.o2jam_base_bpm,
                )
            finally:
                self._state.conversion_input = None
                self._state.conversion_token = None

    async def _start_browser(self) -> None:
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        launch_kwargs: dict[str, Any] = {
            "headless": self.cfg.headless,
            "args": ["--disable-gpu", "--hide-scrollbars", "--mute-audio"],
        }
        channel = (self.cfg.browser_channel or "").strip()
        browser = None
        if channel:
            try:
                browser = await self._playwright.chromium.launch(channel=channel, **launch_kwargs)
                logger.info("浏览器已启动（channel=%s）", channel)
            except Exception as exc:  # noqa: BLE001
                logger.warning("使用 channel=%s 启动失败（%s），回退到内置 Chromium", channel, exc)
        if browser is None:
            try:
                browser = await self._playwright.chromium.launch(**launch_kwargs)
                logger.info("浏览器已启动（内置 Chromium）")
            except Exception as exc:  # noqa: BLE001
                raise RenderError(
                    "无法启动无头浏览器。请执行 `python -m playwright install chromium`，"
                    "或在 .env 中把 REWORK_BROWSER_CHANNEL 设为已安装的浏览器（如 msedge）。"
                    f"原始错误：{exc}"
                ) from exc

        self._browser = browser
        context = await browser.new_context(
            viewport={"width": 780, "height": 1000},
            device_scale_factor=max(1, int(self.cfg.device_scale_factor)),
        )
        self._page = await context.new_page()
        self._page.on("pageerror", lambda err: logger.debug("page error: %s", err))

    async def _close_browser(self) -> None:
        """清空失效句柄，并分别释放浏览器和驱动；调用方须持有渲染锁。"""
        browser, playwright = self._browser, self._playwright
        self._browser = None
        self._page = None
        self._converter_page = None
        self._playwright = None
        for resource, method in ((browser, "close"), (playwright, "stop")):
            if resource is not None:
                try:
                    # 驱动已断开时 close 也可能失败或挂起，不能阻止后续重建。
                    await asyncio.wait_for(getattr(resource, method)(), timeout=10)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("释放浏览器资源失败（%s）：%s", method, exc)

    async def close(self) -> None:
        # 先取锁：保证正在进行的渲染结束后再关闭浏览器。
        async with self._lock:
            try:
                await self._close_browser()
            finally:
                if self._server is not None:
                    self._server.shutdown()
                    self._server.server_close()
                    self._server = None

    # ------------------------------------------------------------------ 渲染
    async def render(
        self,
        osu_text: str,
        background: bytes | None = None,
        *,
        speed_rate: float = 1.0,
        od_flag: str | float | None = None,
        cvt_flag: str | None = None,
        mod_codes: tuple[str, ...] = (),
    ) -> bytes:
        """渲染单张谱面，返回卡片 PNG 字节。"""
        async with self._lock:
            self._state.osu_text = osu_text
            self._state.background = background
            safe_rate = float(speed_rate) if float(speed_rate) > 0 else 1.0
            self._state.analysis_options_json = json.dumps(
                {
                    "speedRate": safe_rate,
                    "odFlag": od_flag,
                    "cvtFlag": cvt_flag,
                    "modCodes": list(mod_codes),
                },
                separators=(",", ":"),
            )
            reference_metrics = await asyncio.to_thread(
                _calculate_reference_metrics,
                osu_text,
                safe_rate,
                od_flag,
                cvt_flag,
            )
            self._state.reference_metrics_json = json.dumps(reference_metrics, separators=(",", ":"))

            started = time.perf_counter()
            logger.info(
                "开始渲染：谱面文本 %d 字符，背景图 %s",
                len(osu_text),
                f"{len(background) / 1024:.0f} KB" if background else "无",
            )
            for attempt in range(2):
                try:
                    await self._ensure_browser()
                    png = await self._render_once()
                    break
                except RenderError:
                    logger.error("渲染失败（用时 %.1fs）", time.perf_counter() - started)
                    raise
                except Exception as exc:  # noqa: BLE001
                    # 断开的 Playwright 管道无法靠刷新原页面恢复，必须连驱动一起重建。
                    await self._close_browser()
                    if attempt == 0:
                        logger.warning("渲染出错，重建浏览器和驱动后重试一次：%s", exc)
                        continue
                    logger.error("重试仍失败（用时 %.1fs）：%s", time.perf_counter() - started, exc)
                    raise RenderError(f"浏览器渲染失败，自动重建后仍未恢复：{exc}") from exc

            logger.info(
                "渲染完成：输出 %.1f KB，用时 %.1fs",
                len(png) / 1024,
                time.perf_counter() - started,
            )
            return png

    async def _wait_until_ready(self, page: Any) -> dict[str, Any]:
        """轮询页面状态直到分析完成，并在等待期间输出进度。

        星等与胶囊数值有 ~400ms 的入场动画，因此必须连续两次读数一致
        才认为稳定，否则会读到动画中间值。
        """
        timeout_sec = self.cfg.page_timeout_ms / 1000
        start = time.perf_counter()
        last_status: str | None = None
        prev_star: str | None = None
        next_heartbeat = start + 5.0

        while True:
            info = await page.evaluate(_READY_CHECK_JS)
            if info["overlayVisible"] or info["error"]:
                return info
            if info["ready"]:
                if info["star"] == prev_star:
                    return info
                prev_star = info["star"]

            now = time.perf_counter()
            status = info.get("status") or "(空)"
            if status != last_status:
                logger.info("  等待分析… 页面状态：%s", status)
                last_status = status
            elif now >= next_heartbeat:
                logger.info("  仍在分析…（已等待 %.0f 秒）", now - start)
                next_heartbeat = now + 5.0

            if now - start >= timeout_sec:
                raise RenderError(
                    f"等待分析结果超时（{timeout_sec:.0f} 秒），页面最后状态：{status}"
                )
            await asyncio.sleep(0.5)

    async def _render_once(self) -> bytes:
        page = self._page

        load_started = time.perf_counter()
        await page.goto(self.base_url, wait_until="load", timeout=self.cfg.page_timeout_ms)
        logger.info("  页面已加载（%.1fs），等待插件分析…", time.perf_counter() - load_started)

        info = await self._wait_until_ready(page)
        if info["overlayVisible"]:
            raise RenderError(
                f"插件分析失败：{info['overlayTitle']} {info['overlayMessage']}".strip()
            )

        status_text = str(info.get("status") or "").strip()
        has_error = status_text.startswith("[Error]")

        star = str(info["star"]).strip()

        if has_error:
            # 插件内部报错时仍会画出卡片，按当前状态直接截图
            logger.warning("  插件分析报错，按当前画面直接出图：%s", status_text)
        else:
            logger.info("  分析完成：星等=%s（用时 %.1fs）", star, time.perf_counter() - load_started)

        # 封面主题：正常运行时由 tosu 的 socket payload 触发，离线渲染没有 socket，
        # 这里直接调用插件自身的 coverTheme 模块，从 /files/beatmap/background 取色垫图。
        if self._state.background:
            logger.info("  正在应用封面背景…")
            try:
                await page.evaluate(
                    "async () => {"
                    " const m = await import('./js/app/coverTheme.js');"
                    " await m.applyCoverThemeForBeatmap('nonebot-rework-cover');"
                    " }"
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("应用封面主题失败（不影响出图）：%s", exc)

        logger.info("  等待动画结束（%.0f ms）…", self.cfg.settle_ms)
        await page.wait_for_timeout(self.cfg.settle_ms)
        await page.evaluate("() => { document.body.style.background = '#000000'; }")

        final = await page.evaluate(_READY_CHECK_JS)
        final_status = str(final.get("status") or "")
        if final_status.startswith("[Error]"):
            logger.warning("  卡片最终状态仍为报错，按现状截图：%s", final_status)
        logger.info(
            "  卡片就绪：谱面=%s  星等=%s",
            final_status or "未知",
            final.get("star") or "?",
        )

        card = await page.query_selector(".main-card")
        if card is None:
            raise RenderError("页面上找不到分析卡片容器 .main-card。")
        box = await card.bounding_box()
        if not box or box["width"] < 1 or box["height"] < 1:
            raise RenderError("分析卡片尺寸异常。")

        logger.info(
            "  正在截图：卡片 %.0f×%.0f（倍率 %s）…",
            box["width"],
            box["height"],
            self.cfg.device_scale_factor,
        )
        return await page.screenshot(
            clip={
                "x": round(box["x"]),
                "y": round(box["y"]),
                "width": round(box["width"]),
                "height": round(box["height"]),
            },
            type="png",
        )
