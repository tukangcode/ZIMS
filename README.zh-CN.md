# ![ZIMS — ZIM Maker Studio](assets/zims-header.png)

### 致谢与特别鸣谢

感谢以下开源项目的维护者和贡献者，让 ZIMS 能将网站、书籍和多媒体内容制作成离线图书馆。

<table>
  <tr>
    <td align="center" width="140"><a href="https://github.com/yt-dlp/yt-dlp"><img src="https://avatars.githubusercontent.com/u/79589310?v=4" width="40" alt="yt-dlp"><br><b>yt-dlp</b></a><br><sub>媒体下载</sub></td>
    <td align="center" width="140"><a href="https://ffmpeg.org/"><img src="https://avatars.githubusercontent.com/u/729418?v=4" width="40" alt="FFmpeg"><br><b>FFmpeg</b></a><br><sub>音视频处理</sub></td>
    <td align="center" width="140"><a href="https://github.com/openzim/libzim"><img src="assets/libzim-book.svg" width="40" alt="libzim"><br><b>libzim</b></a><br><sub>ZIM 读写</sub></td>
    <td align="center" width="140"><a href="https://kiwix.org/"><img src="https://avatars.githubusercontent.com/u/826219?v=4" width="40" alt="Kiwix"><br><b>Kiwix</b></a><br><sub>离线阅读</sub></td>
    <td align="center" width="140"><a href="https://openzim.org/"><img src="https://avatars.githubusercontent.com/u/26540839?v=4" width="40" alt="openZIM"><br><b>openZIM</b></a><br><sub>ZIM 格式与工具</sub></td>
  </tr>
</table>

<details>
<summary>同时感谢以下项目的团队</summary>

[Python](https://www.python.org/) · [python-libzim](https://github.com/openzim/python-libzim) · [lxml](https://lxml.de/) · [Pillow](https://python-pillow.org/) · [pypdf](https://github.com/py-pdf/pypdf) · [PyMuPDF](https://github.com/pymupdf/PyMuPDF) · [psutil](https://github.com/giampaolo/psutil) · [cryptography](https://cryptography.io/) · [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit) · [Termux](https://termux.dev/) · [AppImage](https://appimage.org/).

</details>

---

[English](README.md) · [Bahasa Indonesia](README.id.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

**[最新预发布版 · Windows + Linux + Termux · 2.3.3 Beta 2](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.2)** · **[更新日志](CHANGELOG.md#zh-cn)** · [截图展示](SHOWCASE.md) · [Linux 故障排除](packaging/linux/README.md)

ZIMS 可将视频、音频、电子书和网站制作成 ZIM 文件，用 [Kiwix](https://kiwix.org/) 离线阅读。**源码版本 2.3.3** · [更新记录](CHANGELOG.md#zh-cn) · [上一版本](https://github.com/tukangcode/ZIMS/tree/backup/pre-v2.3.3)

## 安装

- **Windows x64** 在 [Releases](https://github.com/tukangcode/ZIMS/releases) 核对版本。将整个便携包解压到可写目录，保留与 `ZIM_Maker_Kit.exe` 同级的 `bin` 和 `runtime`，双击启动。GitHub 源码压缩包不含便携运行环境。
- **Linux 实验版** 在 Debian 项目目录中执行以下命令。首次安装需要联网。

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh run-linux.sh
```

## 制作第一个归档

1. 在 Hub 启动所需模块，点击 **Start** 和 **Open UI**。可在各界面单独选择简体中文。
2. 在 **Lilith** 中粘贴频道链接或 `@用户名`，选择视频、Shorts 或两者。如果解析失败，请粘贴该作者的公开视频链接，勾选 **从视频链接获取频道**。
3. 先试用 **单页**。例如需要 125 个视频，每页 50 个，依次追加第 1 至 3 页并去重，最后一页保留 25 个。**最新至指定日期** 包含所选日期，每个标签页遇到第一条更早的上传就停止，顺序异常时可能遗漏。**获取全部** 每个标签页最多 10,000 条。筛选仅改变显示结果，构建前请检查勾选项。
4. 字幕、额外元数据和最多 100 条顶层评论均可选。默认保留缓存，便于离线重新打包。ZIM 验证成功后可立即清理缓存，也可在 30 秒倒计时内取消清理。
5. 在 **Luna → PDF 和 EPUB** 中选择目录和书库样式，可选用 PDF 首页或 EPUB 内嵌封面生成缩略图。Linux 用户需要在项目虚拟环境中安装 PyMuPDF 才能生成 PDF 封面。
6. 网站抓取可先试 20 页、深度 2。起始页为 0，点进分类为 1，再点进文章为 2。采样仅计算 HTML。整站模式可启用站点地图，请检查页数与大小限制。Luna 仅读取 robots.txt 中的站点地图信息，不执行 JavaScript。
7. 在 Hub 的 **Archive Integrity Check** 验证文件，再用 Kiwix 或 Terra 打开。局域网共享无需密码，仅在可信网络启用。任务完成后点击 **Stop all & exit**。关闭浏览器标签页后服务仍会运行。

## 在 Windows 上从源码启动

若发布包版本较旧，可从源码运行 2.3.3。安装 Python 3.10 或更高版本，将 FFmpeg、yt-dlp、kiwix-serve 和 kiwix-manage 放入 `bin` 或加入 PATH，在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/tukangcode/ZIMS.git
cd ZIMS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 zmk_main.py hub
```

请仅归档有权使用的内容。项目采用 GPL-3.0-or-later 许可证，不提供担保。详见[许可证](LICENSES/)和[英文完整说明](README.md)。
