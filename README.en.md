<img src="extension/icon128.png" width="72" alt="Shuttle">

# Shuttle for GitHub · 飞梭

[简体中文](README.md) · **English**　｜　Windows x64 · Edge / Chrome 116+ · v0.1.1 Beta

Shuttle adds a **飞梭下载** button beside public GitHub downloads. It tests the origin and mirrors on your current network and uses a local aria2c process to fetch pieces from several sources. The original link keeps its normal behavior by default.

**[Download for Windows x64](https://github.com/Mekathun/Shuttle/releases/download/v0.1.1/Shuttle-0.1.1-windows-x64.zip)** · [Release notes and checksum](https://github.com/Mekathun/Shuttle/releases/tag/v0.1.1) · [Report a problem](https://github.com/Mekathun/Shuttle/issues)

> The interface is currently in Simplified Chinese. Choose the ZIP ending in `windows-x64`. GitHub's automatic source archives omit the Python runtime.

## Get started

1. **Extract the entire ZIP** to a folder you intend to keep. Run `install.cmd` to register the native host for your Windows account. The package includes a minimal Python runtime and uses Windows curl. If aria2c is missing, the installer offers to install it through WinGet. Alternatively, install aria2c, add it to PATH and restart the browser.
2. **Load the extension** at `edge://extensions/` or `chrome://extensions/`. Enable Developer mode, choose **Load unpacked** and select the **extension** subfolder. Open Shuttle and look for **aria2c 已连接** (connected).
3. **Refresh existing GitHub tabs** and click **飞梭下载** beside a public file. The first download tests routes and can take several extra seconds. To review mirrors first, click the network status in the popup to open **线路中心** (Route Center), select mirrors and click **初始化线路** (Initialize).

Mirrors can see your IP address and the requested path. **Use the origin for private or sensitive files.** Shuttle cannot determine whether a manually pasted URL without a query belongs to a private repository.

## Download controls

| Control | What it does |
| --- | --- |
| 飞梭下载 · Shuttle download | Handles release assets, source archives and file downloads in the same public repository. Use 下载方式 (Download mode) to opt into routing ordinary left clicks or turn page enhancements off. |
| 页面增强 · Page enhancements | The switch at the top of the popup hides or restores Shuttle buttons on all GitHub tabs. Turning it off leaves original links untouched and keeps current tasks running. Turning it back on restores your previous mode. |
| 新建下载 · New download | Paste one URL per line or extract links from the current page. Public releases, archives and Raw URLs without query parameters are eligible for local acceleration. |
| 原站下载 · Origin download | Uses the browser, as do context menu downloads and signed links. Supports files on all githubusercontent.com subdomains. URLs containing query parameters are kept off mirrors. |
| 下载队列 · Queue | Runs up to three files at once. Pause, resume or cancel local tasks and expand details for sources, speeds and SHA-256. |
| 线路中心 · Route Center | Select from 13 built-in mirror candidates, add HTTPS prefix mirrors, limit speed per task, rerun tests or enable background checks. |

Local files go to **飞梭** under your Windows Downloads folder. Name collisions get a numeric suffix. Press Ctrl + J for browser transfers. Closing the popup keeps tasks running. Exiting the browser or reloading the extension clears the session queue. Resubmit the same URL to reuse compatible partial data.

## Troubleshooting

**Changed networks?** Shuttle checks local network identifiers before each local task and retests on a new network or after six hours. Optional background checks run a quick test on browser startup and check for network changes every ten minutes. Shuttle does not request your location. Retest manually if your route changes without changing the network identifier.

**Tunnel detected?** Local curl and aria2c ignore application proxy settings. A system tunnel can still route traffic. By default, a detected tunnel blocks local tests, downloads and update checks. Reopen the popup on a direct connection or enable 允许通过隧道路由联网 in Route Center if you accept tunnel traffic. Detection can miss transparent proxies, split routing and mid-transfer changes. The browser and installer use their own settings.

**Missing button or disconnected host?** Refresh the public repository page and check for other extensions rewriting links. After moving the folder, rerun `install.cmd` and reload the extension. Registration allows one folder-derived extension ID at a time. If the host is unavailable, the popup offers a separately authorized single-source browser mode. This mode skips local route preferences and full local digest verification.

**Why did I get an .unverified file?** Shuttle could not obtain an official digest for a common executable type. Verify the entire file against a trusted checksum from its publisher before use. Matching samples cannot establish the integrity of the whole file.

<details>
<summary><strong>How selection and verification work</strong></summary>

- Initialization probes a public aria2 release with a 4 KiB range per mirror, then 256 KiB on up to eight mirrors and 1 MiB on up to four. A full run uses roughly 6 MiB of response bodies plus overhead. Quick checks run the first two stages on up to six candidates.
- Before downloading, Shuttle requests up to 128 KiB of the target from the origin and the top five mirrors, expanding in batches if needed. It groups samples by size and a digest of the first 64 KiB. Origin matches take priority. Without an origin sample or an official digest, at least two sources must agree and the largest group must be unique.
- Up to four sources qualify, excluding candidates below 35% of the fastest sample. aria2c uses up to 16 splits and four connections per server. File size and range support affect actual concurrency and throughput.
- A sustained speed below 48 KiB/s for about 12 seconds without a configured limit, 25 seconds without byte progress or certain network timeouts trigger one reselection and resume attempt. Failure preserves usable partial data.
- Shuttle checks for a GitHub SHA-256 on releases and caches fixed-version digests for one day. When available, aria2c verifies the digest and Shuttle rechecks the file before delivery. Files receive the Windows Internet zone mark.

</details>

## Updates and removal

Finish transfers, extract the new package over the original folder, rerun `install.cmd`, reload the extension and refresh GitHub tabs. Existing GHDL users should keep the same folder. The default mode adds a separate button. Release builds support manual or optional daily checks for 0.1.x Beta updates. Installation is manual.

Run `uninstall.cmd` and remove the extension from the browser. Downloads, partial files and caches remain. See the [privacy notes in Chinese](PRIVACY.md) for storage locations. Shuttle operates without a telemetry service or a public aria2 RPC listener.

## Development

Use Node.js 22, standard Windows x64 CPython 3.13 or 3.14, and aria2c.

```powershell
node --test tests/extension.test.mjs
python -B tests/native_test.py
python -B tests/loopback_test.py -v
python -B tools/build.py
```

The optional `python -B tests/large_file_test.py -v` requires at least 6 GiB free on the temporary volume. It tests loopback range responses up to 1 TiB and transfers a 5 GiB + 123 byte file with pause, resume and full SHA-256 verification.

The loopback suite serves a generated 16 MiB sample on 127.0.0.1 through 127.0.0.3. To serve a local file instead, set `SHUTTLE_FIXTURE`. The sample is never executed. For browser tests install playwright-core, set `CHROME` to Chrome for Testing and run `node tests/browser.cjs`. Set `EXPECT_NATIVE=1` and pass the registered extension directory as the first argument to check the installed host.

Build output goes to `dist/`. GitHub Actions tests matching v0.1.x tags and creates a draft release. After review, publish the new version as Latest and keep Beta in the title. Builds with `GITHUB_REPOSITORY` set include the corresponding update source.

[Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](NOTICE.md)

## Acknowledgements

Thanks to the projects that inspired Shuttle’s interface.

- [GitHub 中文化](https://github.com/setube/github-chinese) inspired the separate button beside GitHub’s download links.
- [AriaNg](https://github.com/mayswind/AriaNg) inspired the task details and speed history.
