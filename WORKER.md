# Worker 评分入口

`nonebot_plugin_rework/tosu_plugin/js/worker/fixedDensity.mjs` 提供不依赖 NoneBot、浏览器或网络的 `scoreFixedDensity(osuText)`。它直接调用同一版本的解析器、Fixed Density 评分器及段位函数，不复制参数或改变分数。当前入口只接受默认设置下非空的 4K、6K、7K Mania，返回 RC、LN 原始分和段位。这个入口不处理倍速、改谱、参考分、网页及图像输出。

调用方按提交锁定本依赖；上游更新后，先比较同样的 4K/6K/7K 单键、和弦、长按谱及段位，再调整锁定版本。此分支不修改 QQ 命令、默认分支或原评分器。

## 参考评分

`js/worker/references.mjs`（相对于 `nonebot_plugin_rework/tosu_plugin/`）提供 `scoreReferences(osuText, { speedRate })`，返回原始 `sunnyRework`、`sunnyEstDiff` 和 `osuSr`。它接受非空 1–18K Mania 谱面及正倍速，不接收 OD 覆盖、Mods 或转谱选项。单物件谱、11–18K 谱，以及丢掉首音后存在空列的谱，保留旧版的 Sunny 空值，OsuSR 仍可计算。有 Sunny 分数的谱中，4K/5K/6K/7K/9K 查旧段位表，其他键数维持 `Unsupported` 标签。调用方负责处理图像和展示舍入。

- Baka `66fc4d5` 锁定工具箱 [`d6d6d7e`](https://github.com/InFengQwQ/nonebot-plugin-osumania-toolkit/tree/d6d6d7ee30b3bb83d781549016b7ac36892bd311)。OsuSR 按其 `algorithm/official.py` 移植，不改用新版 lazer 或外部 WASM，Sunny 保留本仓原评分器并按同一工具箱的 `data/intervals.py` 查段位。工具箱上游见 [LeoBlackMT/nonebot-plugin-osumania-toolkit](https://github.com/LeoBlackMT/nonebot-plugin-osumania-toolkit) 及 [MIT 告示](TOOLKIT-LICENSE)。该告示不重新授权原 Rework 代码。
- `node --test tests-js/references.test.mjs` 覆盖 1K/2K/4K/5K/6K/7K/8K/9K/10K/16K/18K 谱面和 0.75/1/1.5 倍速，使用已锁 Python 评分的 96 份基准，另测单物件、空列、同拍排序与不支持的选项。该校验不证明 Cloudflare 免费档 CPU 性能。
