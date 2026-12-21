# Windows 路径与恢复

## 确定本次配置

| 数据 | 位置及处理范围 |
| --- | --- |
| Claude Code | 默认 `%USERPROFILE%\.claude`。若设置了 `CLAUDE_CONFIG_DIR`，使用该绝对路径。只读取当前进程的环境变量。 |
| 本地身份 | 默认检查 `%USERPROFILE%\.claude.json` 及配置目录内的 `.claude.json`。若使用独立配置目录，仅检查该目录内的文件，避免改写默认用户配置。 |
| CLI 内部备份 | 配置目录内 `backups\.claude.json.backup.*`。仅轮换时同步已有字段。缺少主文件时不单独改写备份。 |
| 已存储的登录 | 配置目录的 `.credentials.json`。若设置 `CLAUDE_SECURESTORAGE_CONFIG_DIR`，本脚本只检查指定目录的同名文件。优先通过应用的登录与退出功能管理会话。 |
| CLI 默认清单 | 配置目录内 `cache`、`stats-cache.json`、`telemetry`、`usage.jsonl`、`usage.with-fix.jsonl` 和 `%LOCALAPPDATA%\claude-cli-nodejs\Cache`。 |
| Desktop 候选目录 | `%APPDATA%\Claude`、`%LOCALAPPDATA%\Claude-Data`、`%LOCALAPPDATA%\Claude`，以及下方两个商店包的 `LocalCache\Roaming\Claude`。 |
| Desktop 默认清单 | 各候选目录内存在的 `Cache`、`Code Cache`、`GPUCache`、`DawnCache`、`logs`、`Crashpad\reports`。不移动整个桌面端目录。 |

脚本仅匹配以下两个商店包路径。其他包名不作猜测。

```text
%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude
%LOCALAPPDATA%\Packages\AnthropicPBC.Claude_fnn82j28hfe8t\LocalCache\Roaming\Claude
```

路径依据可查阅 [Claude Code 设置](https://code.claude.com/docs/en/settings)、[凭据管理](https://code.claude.com/docs/en/authentication) 和 [配置目录环境变量](https://code.claude.com/docs/en/env-vars)。商店包路径和账号缓存键是本脚本的匹配范围，版本不同可能找不到。遇到用户目录外路径、UNC、链接、目录联接或其他重解析点时停止。备份树内的链接也可能阻止清理。

## 可选修改

- 身份轮换只更新已存在的 ID，并按脚本的 `ACCOUNT_CACHE` 集合移除已知顶层键。保留其他键，如 MCP 和项目设置。完整备份含原始内容。此操作不改变硬件或服务器数据。
- 精简模式只设置或移除 `settings.json` 中的 `env.CLAUDE_CODE_SIMPLE`，保留其他环境变量及遥测选项。
- 时区选项使用 Windows 的 `tzutil`，目标值为 `Taipei Standard Time`。原时区记录在清单里。权限不足会停止。

## 批次与恢复

在 `%USERPROFILE%\ClaudeCleanupBackups\Windows\batch-时间戳` 下，`backup` 保存 CLI 配置树、身份配置和额外目标副本，`json-before` 保存修改前的 JSON，`quarantine` 存放隔离项。脚本用 `icacls` 限制批次目录的访问权限。备份未加密，且可能包含聊天、密钥和令牌。

`manifest.json` 的 `state` 记录进度。

| 状态 | 含义与处理 |
| --- | --- |
| backed-up | 已有备份清单，尚未记录完成。核对后可尝试恢复。 |
| partial | 清理中断。保留批次，可用同一批次恢复。 |
| complete | 清理完成。需要撤销时按技能入口执行恢复。 |
| restoring | 恢复尚未完成。解除占用后重新预览剩余内容，在对话中确认后继续。已还原的条目会重新校验。 |
| restored | 已恢复，无须重复运行。 |

恢复按原始路径及文件内容校验。新生成的同名缓存或重新登录后生成的凭据会触发冲突保护。若清单缺失、哈希不符或发生无法判定的中断，保留副本，人工核对后再决定。不要把完整配置树直接覆盖到当前目录。

## 维护者测试

在技能根目录运行 `py -3 -B -m unittest discover -s tests -v`。测试创建临时样本，模拟交互与时区切换，不对实际 Claude 目录执行清理。Windows 专项检查在其他系统会跳过。正式操作前在目标 Windows 对话中先预览。
