<img src="extension/icon128.png" width="72" alt="飞梭图标">

# 飞梭 · Shuttle for GitHub

**简体中文** · [English](README.en.md)　｜　Windows x64 · Edge / Chrome 116+ · v0.1.0 Beta

GitHub Release 下载太慢？在附件旁点 **飞梭下载**，飞梭会先测试你当前网络上的原站和镜像，再用本机 aria2c 从多个来源分片下载。点原来的文件名，仍由浏览器照常下载。

**[下载 Windows x64 安装包](https://github.com/Mekathun/Shuttle/releases/download/v0.1.0/Shuttle-0.1.0-windows-x64.zip)** · [发布说明与校验值](https://github.com/Mekathun/Shuttle/releases/tag/v0.1.0) · [反馈问题](https://github.com/Mekathun/Shuttle/issues)

> 请下载文件名带 `windows-x64` 的 ZIP。GitHub 自动生成的 Source code 不含 Python 运行时。当前界面为简体中文。

## 三步开始

1. **解压并安装**。把整个 ZIP 解压到准备长期保留的文件夹。双击 `install.cmd`，为当前 Windows 用户注册本地组件。安装包自带精简 Python，依赖系统 curl。若缺少 aria2c，安装器会询问是否用 WinGet 联网安装。也可以自行安装 aria2c、加入 PATH 后重启浏览器。
2. **加载扩展**。打开 `edge://extensions/` 或 `chrome://extensions/`，开启开发者模式，点「加载已解压的扩展程序」，选择解压目录里的 **`extension` 子文件夹**。打开飞梭，确认顶部显示「aria2c 已连接」。
3. **下载公开文件**。刷新已打开的 GitHub 页面，点击附件旁的「飞梭下载」。首次使用会自动测速，可能需要几十秒。也可在弹窗上方点进「线路中心」，先选择允许使用的镜像，再点「初始化线路」。

镜像能看到你的 IP 和请求的文件路径。**私有仓库、敏感文件请用原站。** 手动粘贴时，飞梭无法判断无参数链接所属仓库是否公开。

## 怎么选下载方式

| 入口 | 适合的场景 |
| --- | --- |
| GitHub 页面上的「飞梭下载」 | 当前公开仓库的 Release 附件、源码包和文件页下载图标。默认保留原入口，也可在「下载方式」选择接管普通左键点击或关闭增强。 |
| 弹窗 | 每行粘贴一个地址，或提取当前页的文件链接。公开 Release、源码包和无查询参数的 Raw 文件可使用本地加速。 |
| 原站下载、右键菜单 | 支持各类 `*.githubusercontent.com` 文件。带查询参数或签名的链接只由浏览器从原站下载。 |
| 下载队列 | 同时处理最多 3 个文件。可暂停、继续、取消本地任务，展开查看来源、速度和 SHA-256。 |
| 线路中心 | 启用或禁用 13 个内置候选镜像，添加自定义 HTTPS 前缀镜像，设置单任务限速，手动重测或开启后台复查。 |

本地下载保存在系统下载目录的 **飞梭** 子文件夹，同名自动编号。浏览器下载按 Ctrl + J 查看。关闭弹窗不影响下载。退出浏览器或重新加载扩展会清空会话队列，重新提交相同地址可复用匹配的断点。

## 常见问题

**换了城市或 Wi-Fi，需要手动重测吗？**

每次本地下载前都会检查网络。新网络或缓存超过 6 小时会重新测速。可选的后台复查会在浏览器启动时快速检测，每 10 分钟检查网络变化。飞梭只使用本机网络标识，不获取地理位置。若网络标识没变但出口发生变化，请在线路中心手动重测。

**为什么显示「已检测到隧道」？**

本地 curl 和 aria2c 忽略应用层代理设置，但系统 TUN 可能接管流量。检测到常见隧道路由时，默认暂停本地测速、下载和更新检查。切至直连后重新打开弹窗。若愿意使用该路由，可在线路中心开启「允许通过隧道路由联网」。检测无法覆盖所有透明代理、分流或传输中的路由变化。浏览器下载和安装器沿用各自的网络设置。

**没有按钮或本地组件未连接怎么办？**

先刷新 GitHub 页面，确认仓库公开、下载链接未被其他扩展改写。若移动过文件夹，请从新目录重跑 `install.cmd` 并重新加载扩展。一次只注册一个目录对应的扩展 ID。未连接本地组件时，弹窗可另行授权浏览器单源镜像模式，该模式不使用本地线路设置和完整摘要校验。

**为什么文件名以 `.unverified` 结尾？**

飞梭未能取得 GitHub 官方摘要，给常见可执行文件加了提示后缀。请先从发布者的可信渠道取得完整校验值再核对文件。多个镜像的开头一致也不能保证整个文件可信。

<details>
<summary><strong>选源、流量和校验细节</strong></summary>

- 初始化时，以 aria2 公开发布包为样本，每站先试 4 KiB Range 请求，最多 8 站测试 256 KiB，再对前 4 站测试 1 MiB。完整初始化约需 6 MiB 响应体，另有协议开销。快速复查只测前 6 个候选的前两轮。
- 下载前复查原站和排名靠前的 5 个镜像，每站请求目标文件开头最多 128 KiB。候选不足时分批扩大。按文件大小和前 64 KiB 的摘要分组，优先与原站一致。缺少原站样本和官方摘要时，至少两站一致且最大组不能并列。
- 最多选 4 个来源，排除速度不足最快源 35% 的候选。aria2c 最多分配 16 个分片，每站最多 4 个连接。实际并发和速度受文件大小及服务器分片支持影响。
- 未主动限速时持续约 12 秒低于 48 KiB/s，或 25 秒无字节变化、部分网络超时，将重新选源并最多尝试续传一次。失败时保留可用断点，不静默改用浏览器。
- Release 文件尝试读取 GitHub 官方 SHA-256，固定版本的摘要缓存一天。存在摘要时由 aria2c 校验，交付前再次核对大小和完整摘要。文件写入 Windows Internet 区域标记。

</details>

## 升级与卸载

先完成下载，再覆盖原目录中的同名文件，重跑 `install.cmd`，到扩展管理页点「重新加载」并刷新 GitHub。旧版 GHDL 用户请保留原路径，新版默认只加独立按钮。发布包可手动或自愿每日检查 `0.1.x` Beta 更新，需手动安装。

卸载时运行 `uninstall.cmd`，再从浏览器移除扩展。下载、断点和缓存会保留，清理方法见[隐私说明](PRIVACY.md)。

## 开发与发布

使用 Node.js 22、Windows x64 标准 CPython 3.13 或 3.14 和 aria2c。

```powershell
node --test tests/extension.test.mjs
python -B tests/native_test.py
python -B tests/loopback_test.py -v
python -B tools/build.py
```

回环测试默认生成 16 MiB 样本，也可将 `SHUTTLE_FIXTURE` 指向本地大文件。仅绑定 127.0.0.1 至 127.0.0.3，不执行样本。浏览器测试另需 playwright-core 和 Chrome for Testing，将 `CHROME` 设为可执行文件路径，运行 `node tests/browser.cjs`。如需检查已注册组件，将 `EXPECT_NATIVE` 设为 1，并传入对应的 extension 绝对路径作为第一个参数。

构建输出在 `dist/`。GitHub Actions 对匹配版本的 `v0.1.x` 标签运行测试并创建发布草稿。审核通过后，将新版本发布为 Latest，标题保留 Beta 标识。设置 `GITHUB_REPOSITORY` 的构建会写入对应仓库的更新地址。

[版本记录](CHANGELOG.md) · [MIT 许可](LICENSE) · [第三方说明](NOTICE.md)

## 致谢

感谢以下项目为飞梭的交互设计提供灵感。

- [GitHub 中文化](https://github.com/setube/github-chinese) 让我们想到在 GitHub 原下载入口旁增加独立按钮。
- [AriaNg](https://github.com/mayswind/AriaNg) 为下载任务详情和速度历史的展示提供了参考。
