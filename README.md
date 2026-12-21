# AI 软件安装工具包

Clash Verge 网络配置与 Claude 本机清理的安装流程和配套文件。

本仓库不包含任何账号、密码、订阅链接或节点信息；订阅链接由安装人员单独私下提供。

## 下载

最新版本（链接固定不变）：

| 文件 | 用途 |
| --- | --- |
| [ai-install-kit.zip](https://github.com/Aidongo/ai-install-kit/releases/latest/download/ai-install-kit.zip) | 完整教程包：环境配置流程 + 白名单脚本 + Claude 清理 Skill |
| [clash-whitelist.js](https://github.com/Aidongo/ai-install-kit/releases/latest/download/clash-whitelist.js) | 白名单脚本（1.3） |
| [claude-cleanup.zip](https://github.com/Aidongo/ai-install-kit/releases/latest/download/claude-cleanup.zip) | Claude 清理 Skill，Mac（第 3 章） |
| [claude-cleanup-windows.zip](https://github.com/Aidongo/ai-install-kit/releases/latest/download/claude-cleanup-windows.zip) | Claude 清理 Skill，Windows 重装清理版（第 3 章） |

历史版本见 [Releases](https://github.com/Aidongo/ai-install-kit/releases)，每个版本附 `SHA256SUMS.txt`。

## 环境配置流程

按顺序一步步做。遇到和下面描述不一样的情况，先停下来联系安装人员。

### 第 1 章 网络环境配置

安装 Clash Verge，导入订阅和白名单规则，然后开启代理。

#### 1.1 安装 Clash Verge

先确认电脑类型，点对应链接下载（官方 GitHub，v2.5.10）：

| 电脑 | 怎么确认 | 下载 |
| --- | --- | --- |
| Mac Apple 芯片 | 苹果菜单 → 关于本机，显示「Apple M…」 | [Apple 芯片版](https://github.com/clash-verge-rev/clash-verge-rev/releases/download/v2.5.10/Clash.Verge_2.5.10_aarch64.dmg) |
| Mac Intel 芯片 | 苹果菜单 → 关于本机，显示「Intel」 | [Intel 芯片版](https://github.com/clash-verge-rev/clash-verge-rev/releases/download/v2.5.10/Clash.Verge_2.5.10_x64.dmg) |
| Windows 10 / 11 | 64 位系统通用 | [Windows 版](https://github.com/clash-verge-rev/clash-verge-rev/releases/download/v2.5.10/Clash.Verge_2.5.10_x64-setup.exe) |

安装：

- **Mac**：打开 DMG，把 Clash Verge 拖进「应用程序」，然后打开。提示无法验证开发者时，到「系统设置 → 隐私与安全性」点「仍要打开」。
- **Windows**：运行安装程序，装在默认目录。提示「Windows 已保护你的电脑」时点「更多信息 → 仍要运行」。
- 弹出授权请求一律允许。

下载很慢或失败时，联系安装人员获取安装包。

#### 1.2 导入订阅链接

「订阅」页粘贴订阅链接 → 导入 → 点选该订阅。

#### 1.3 导入白名单规则

1. 打开 [`网络配置/公网白名单-追加补丁.js`](网络配置/公网白名单-追加补丁.js)（或下载 `clash-whitelist.js`），全选复制。
2. Clash「订阅」页右键订阅卡片 → 「扩展脚本」。
3. 保留原有内容，在最后一个 `}` 后面另起一行粘贴。
4. 保存 → 右键订阅卡片 → 重新激活订阅。

#### 1.4 开启代理

1. 「代理」页选「规则」模式和节点。
2. 「设置」页打开「系统代理」和「虚拟网卡模式」（TUN）。开 TUN 时如果提示安装服务，按提示安装并授权（Mac 输入开机密码，Windows 点「是」）。
3. 「设置」页「Clash 设置」里关闭「IPv6」。

### 第 2 章 浏览器配置

开启代理后再做。安装 Brave 和 WebRTC 插件，在 Brave 里完成网络测试，再用隐私窗口打开 Claude。

#### 2.1 安装 Brave 浏览器

按电脑点链接下载 Brave（官方）：

| 电脑 | 下载 |
| --- | --- |
| Mac Apple 芯片 | [Apple 芯片版](https://laptop-updates.brave.com/latest/osxarm64) |
| Mac Intel 芯片 | [Intel 芯片版](https://laptop-updates.brave.com/latest/osx) |
| Windows 10 / 11 | [Windows 版](https://laptop-updates.brave.com/latest/winx64) |

安装：

- **Mac**：打开 DMG，把 Brave Browser 拖进「应用程序」，然后打开。
- **Windows**：运行安装程序，它会联网下载并自动装完。卡住时改用[离线安装包](https://github.com/brave/brave-browser/releases/latest/download/BraveBrowserStandaloneSetup.exe)。
- 首次打开时的导入书签、设为默认浏览器等提示可以跳过。

#### 2.2 安装 WebRTC 插件

防止浏览器绕过代理暴露本地 IP。

1. 用 Brave 打开 [WebRTC Leak Prevent](https://chromewebstore.google.com/detail/webrtc-leak-prevent/eiadekoaikejlgdbkbdfeijglgfdalml) → 「添加至 Chrome」→「添加扩展程序」。
2. 地址栏右侧拼图图标 → WebRTC Leak Prevent 旁的「⋮」→「选项」。
3. 「IP handling policy」选 `Disable non-proxied UDP (force proxy)`，点「Apply settings」。
4. 地址栏打开 `brave://extensions` → WebRTC Leak Prevent 的「详细信息」→ 打开「在隐私窗口中允许」（Allow in Private）。2.4 的隐私窗口里插件才会生效。

#### 2.3 测试网络环境

在 Brave 里逐项打开，五项都通过才算完成。

| # | 测试 | 打开 | 通过标准 |
| --- | --- | --- | --- |
| 1 | 出口 IP | [ippure.com](https://ippure.com)、[ipok.io](https://ipok.io)、[ping0.cc](https://ping0.cc) | 3 个网站中至少 2 个显示风险值 ≤ 5%，且不是机房 IP |
| 2 | 国内直连 | [www.163.com](https://www.163.com) | Clash「连接」页筛选 `163.com`，显示 `DIRECT` |
| 3 | DNS 泄漏 | [browserleaks.com/dns](https://browserleaks.com/dns) | 没有本地运营商或国内的 DNS 服务器 |
| 4 | WebRTC 泄漏 | [browserleaks.com/webrtc](https://browserleaks.com/webrtc) | 显示的公网 IP 不是本地宽带 IP |
| 5 | Claude 出口 IP | [ip.net.coffee/claude](https://ip.net.coffee/claude/) | 显示住宅 IP，不是机房、Tor 或高风险 IP |

- 第 2 项只用白名单内的网站测，例如 163.com、alipay.com、feishu.cn。
- 第 4 项不通过时，先确认 WebRTC Leak Prevent 已按 2.2 设置，以及 1.4 的 TUN 已打开、IPv6 已关闭，然后重测。

#### 2.4 用隐私窗口打开 Claude

每次在 Brave 里用 Claude 前，先清掉之前的记录，再开隐私窗口。

1. 清除浏览数据：Brave 右上角菜单 ≡ →「删除浏览数据」（Mac `⌘⇧⌫`，Windows `Ctrl+Shift+Delete`）→ 时间范围选「时间不限」，勾选「浏览记录」「Cookie 及其他网站数据」「缓存的图片和文件」→「删除数据」。
2. 打开隐私窗口：菜单 ≡ →「新建隐私窗口」（Mac `⌘⇧N`，Windows `Ctrl+Shift+N`）。不要用带 Tor 的隐私窗口。
3. 在隐私窗口里打开 [claude.ai](https://claude.ai)。

关掉隐私窗口后登录状态会清空，下次用 Claude 时重新按这三步来。

### 第 3 章 Claude 环境清理

从未装过 Claude Code 和 Claude Desktop 的电脑可跳过本章。**Windows 用户请提前保存工作区文件，完整重置后本地历史、设置和登录将不再可用。**

1. 保存工作，正常退出 Claude Code 和 Claude Desktop。
2. Mac 用 [claude-cleanup.zip](https://github.com/Aidongo/ai-install-kit/releases/latest/download/claude-cleanup.zip)，Windows 用 [claude-cleanup-windows.zip](https://github.com/Aidongo/ai-install-kit/releases/latest/download/claude-cleanup-windows.zip)。把对应的 ZIP 拖进 Codex 对话框，发送下面这段话。

> 请解压这个 Skill，按 SKILL.md 先只读预览。Windows 按重装前完整重置处理，列出旧登录、身份文件、历史、记忆、设置、Skills 和桌面工作区的实际范围、影响与备份位置。等我在本对话确认后，再备份、校验、移出并报告结果。Mac 按 Mac 版流程预览。

3. **Windows** 在对话里核对清单，回复「按清单重置」「改为只清缓存」或「取消」。变更范围后需要重新确认。
4. **Mac** 按 Mac 版 Skill 的提示核对最终清单，在终端输入 `CONFIRM`。
5. 记下备份位置。如需撤销 Windows 重置，先在同一对话说「恢复刚才那次清理」，核对批次后回复「按清单恢复」。如果已生成新配置，脚本会停止，避免覆盖或混用数据。

Windows 重装会把当前配置中的旧登录、身份文件（含 machineID 和 userID）、本地历史与记忆、设置、Skills、插件、MCP 和已识别的桌面数据一并移出。请先另存 Cowork 和临时工作区的重要文件，之后需要重新登录。

本机仍保留可恢复的备份和隔离副本，可能含聊天与凭据，请勿分享。脚本不卸载应用，不改系统时区，不处理浏览器、外部项目、其他用户或云端数据。重新登录或打开原项目后，仍可能看到旧内容。

Windows 需要 Python 3.10 或更高版本。若 Codex 提示缺少 Python，可从 [python.org](https://www.python.org/downloads/) 安装。Mac 按系统提示安装命令行开发者工具。

## 仓库结构

```
网络配置/公网白名单-追加补丁.js     Clash 扩展脚本补丁（20261109 版）
Claude清理/claude-cleanup/          Claude 本机清理 Skill（macOS）
Claude清理/claude-cleanup-windows/  Claude 本机清理 Skill（Windows）
```

Clash Verge Rev 不在本仓库重新分发，请从其[官方 Release](https://github.com/clash-verge-rev/clash-verge-rev/releases) 下载。
