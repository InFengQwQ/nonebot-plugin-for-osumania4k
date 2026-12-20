# Worker 评分入口

`nonebot_plugin_rework/tosu_plugin/js/worker/fixedDensity.mjs` 提供不依赖 NoneBot、浏览器或网络的 `scoreFixedDensity(osuText)`。它直接调用同一版本的解析器、Fixed Density 评分器及段位函数，不复制参数或改变分数。当前入口只接受默认设置下非空的 4K、6K、7K Mania，返回 RC、LN 原始分和段位。倍速、改谱、参考分、网页和图像输出不由此入口提供。

调用方按提交锁定本依赖；上游更新后，先比较同样的 4K/6K/7K 单键、和弦、长按谱及段位，再调整锁定版本。此分支不修改 QQ 命令、默认分支或原评分器。
