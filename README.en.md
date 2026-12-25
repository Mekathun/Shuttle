<img src="extension/icon128.png" width="72" alt="Shuttle">

# Shuttle for GitHub · 飞梭

[简体中文](README.md) · **English**　｜　Windows x64 · Edge / Chrome 116+ · v0.1.1 Beta

Shuttle adds **飞梭下载** beside public GitHub files. Local aria2c downloads pieces in parallel from the highest-ranked enabled source and streams them to the browser. The browser controls the download panel, default directory, Save As prompts and duplicate names. Press **Ctrl + J** to see transfers.

**[Download for Windows x64](https://github.com/Mekathun/Shuttle/releases/download/v0.1.1/Shuttle-0.1.1-windows-x64.zip)** · [SHA-256](https://github.com/Mekathun/Shuttle/releases/download/v0.1.1/Shuttle-0.1.1-windows-x64.zip.sha256) · [Release notes](https://github.com/Mekathun/Shuttle/releases/tag/v0.1.1) · [Report a problem](https://github.com/Mekathun/Shuttle/issues)

> **Revised December 26, 2026** · If you installed the earlier v0.1.1, download and install this revision manually. The version checker cannot detect a same-version replacement.
>
> The interface is currently in Simplified Chinese. Choose the ZIP ending in `windows-x64`. GitHub's automatic source archives omit the Python runtime.

## Get started

1. **Extract the entire ZIP** to a folder you intend to keep. Run `install.cmd` to register the native host for your Windows account. The package includes a minimal Python runtime and uses Windows curl. If aria2c is missing, the installer offers to install it through WinGet. Alternatively, install aria2c, add it to PATH and restart the browser.
2. **Load the extension** at `edge://extensions/` or `chrome://extensions/`. Enable Developer mode, choose **Load unpacked** and select the **extension** subfolder. Open Shuttle and look for **✓ 本机中转** (connected).
3. **Refresh existing GitHub tabs** and click **飞梭下载** beside a public file. Shuttle uses the previous ranking. Without samples it uses GitHub alone. To enable mirrors, open **线路中心** (Route Center), select trusted mirrors, save and click **重新测速** (Retest).

Mirrors can see your IP address and the requested path. **Use the origin for private or sensitive files.** Shuttle cannot determine whether a manually pasted URL without a query belongs to a private repository.

## Download controls

| Control | What it does |
| --- | --- |
| 飞梭下载 · Shuttle download | Handles release assets, source archives and file downloads in the same public repository. Use 下载方式 (Download mode) to opt into routing ordinary left clicks or turn page enhancements off. |
| 页面增强 · Page enhancements | The switch at the top of the popup hides or restores Shuttle buttons on all GitHub tabs. Turning it off leaves original links untouched and keeps current tasks running. Turning it back on restores your previous mode. |
| 新建下载 · New download | Paste one URL per line or extract links from the current page. Public releases, archives and Raw URLs without query parameters are eligible for local acceleration. |
| 原站下载 · Origin download | Uses the browser, as do context menu downloads and signed links. Supports files on all githubusercontent.com subdomains. URLs containing query parameters are kept off mirrors. |
| 浏览器下载 · Browser downloads | Opens the browser download history. The folder icon opens the default browser download directory. Closing the popup keeps downloads running. |
| 线路中心 · Route Center | Choose from 13 built-in candidates, add custom HTTPS prefix mirrors, change proxy settings, limit speed per task or retest manually. |

## Downloads and networking

**When does Shuttle run speed tests?** Only when you click 重新测速. Startup, changed networks, old records, new downloads and slow transfers never start tests. The popup and Route Center compare local network identifiers, tunnel status and proxy settings with the last test. Changes are informational. Older records lack a proxy fingerprint. A proxy may change its exit without changing its local address.

**How do I disable the proxy?** Uncheck 允许使用系统代理 in Route Center and save. The default allows environment or static Windows HTTP proxies. Turning it off ignores these application proxies for new relay downloads, manual tests and update checks. A system TUN can still route traffic. Browser origin downloads use the browser’s own network settings.

**Why does the source say 127.0.0.1?** Each accelerated transfer uses a temporary loopback URL. Leave space for a copy in the temporary directory and another at the browser destination. Completing or canceling normally clears the relay copy. Exiting the browser or reloading the extension invalidates the temporary URL. Restart from the original link.

**Missing button or host?** Refresh the public GitHub page, check other extensions and rerun the installer after moving the folder. Only one folder-derived extension ID is registered at a time. If the relay cannot start, the browser uses the origin.

**Selection and verification** · A manual test samples a public aria2 release at 4 KiB per mirror, then 256 KiB for up to eight and 1 MiB for up to four. Each transfer uses one file source at a time, with up to 16 connections depending on file size and range support. Backups receive no traffic during normal transfers.

After connection retries, a failed source, 12 seconds without progress, or 15 seconds averaging under 64 KiB/s with no user speed cap triggers failover. Shuttle tries up to two backup mirrors in order, then GitHub. Pauses reset the timers. Switching preserves the browser task and never runs speed tests or changes the ranking.

With an official digest and a usable checkpoint, the next source resumes partial data and the final file must pass verification. Otherwise Shuttle can fetch a fresh copy and compare previously available pieces before continuing. This may pause browser progress and require another temporary copy.

Shuttle checks for an official GitHub SHA-256 for release assets and caches fixed-version digests for a day. If available, the entire file must match before the last bytes are delivered. Common executables without a digest use the origin alone. For other files without digests, verify the file against a trusted publisher checksum.

## Updates and removal

Finish transfers, extract the new package over the original folder, rerun `install.cmd`, reload the extension and refresh GitHub tabs. Existing GHDL users should keep the same folder. The default mode adds a separate button. Release builds support manual or optional daily checks for 0.1.x Beta updates. Installation is manual.

Run `uninstall.cmd` and remove the extension from the browser. Downloads, partial files and caches remain. See the [privacy notes in Chinese](PRIVACY.md) for storage locations. Shuttle operates without a telemetry service or a public aria2 RPC listener.

## Development

Use Node.js 22, standard Windows x64 CPython 3.13 or 3.14, and aria2c.

```powershell
node --test tests/extension.test.mjs
python -B tests/native_test.py
python -B tests/loopback_test.py -v
python -B tests/relay_test.py -v
python -B tests/benchmark.py
python -B tools/build.py
```

The optional `python -B tests/large_file_test.py -v` requires at least 6 GiB free on the temporary volume. It tests loopback range responses up to 1 TiB and transfers a 5 GiB + 123 byte file with pause, resume and full SHA-256 verification.

The loopback suite serves a generated 16 MiB sample on 127.0.0.1 through 127.0.0.3. To serve a local file instead, set `SHUTTLE_FIXTURE`. The sample is never executed. For browser tests install playwright-core, set `CHROME` to Chrome for Testing and run `node tests/browser.cjs`. With OpenSSL available, run `node tests/downloads.cjs` for real browser downloads. Set `EXPECT_NATIVE=1` and pass the registered extension directory as the first argument to check the installed host.

Build output goes to `dist/`. GitHub Actions tests matching v0.1.x tags and creates a draft release. After review, publish the new version as Latest and keep Beta in the title. Builds with `GITHUB_REPOSITORY` set include the corresponding update source.

[Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](NOTICE.md)

## Acknowledgements

Thanks to the projects that inspired Shuttle’s interface.

- [GitHub 中文化](https://github.com/setube/github-chinese) inspired the separate button beside GitHub’s download links.
- [AriaNg](https://github.com/mayswind/AriaNg) inspired task details in earlier versions.
