# 央视频 / 央视网下载器（yangshipin-downloader）

一个基于 Python + tkinter 的桌面工具：粘贴央视频（yangshipin.cn）或央视网（tv.cctv.com）视频链接，自动识别剧集、选择清晰度、勾选后批量下载，绿色便携、无需安装。

当前版本：v1.4

## 下载

不想装 Python、不想自己打包，可直接使用打包好的 Windows 免安装版：

**[下载最新版本（Releases）](https://github.com/breeze3000/yangshipin-downloader/releases/latest)**

解压即用、免安装、不写注册表。注意包内**不含 ffmpeg**：央视频（yangshipin.cn）链接无需 ffmpeg 即可使用；央视网（tv.cctv.com）链接需自行安装 ffmpeg，详见下文「运行环境与依赖」。

## 功能特性

- **央视频 CDP 抓流**：通过 Chrome DevTools Protocol 驱动本机 Edge / Chrome（无头模式），自动点开页面「选集」、逐集切换并捕获播放器真实 mp4 直链，不依赖任何私有 API。
- **央视网官方接口 + HLS**：解析页面 guid，调用央视网官方点播接口获取播放信息，按码率档位（850 → 640×360、450 → 480×270）挑选可用 m3u8，再交给 ffmpeg 边拉边封装为 mp4。
- **清晰度选择**：界面提供「自动（最高可用）/ 超清 720P / 高清 480P / 流畅 270P」四档；央视频支持通过播放器清晰度菜单切换到 480P，下载完成后用 ffprobe 显示成片实际分辨率。
- **多集识别（含书名号标题）**：从页面 DOM 中定位「选集」容器，解析「第 N 集：标题」结构，兼容《门捷列夫很忙》这类剧名带书名号的标题（v1.3 修复项）；单集页面自动退化为单条记录。
- **绿色便携**：运行数据写在程序同目录 `ysp_data\`（目录不可写时自动回退系统临时目录），默认下载目录为程序目录下 `下载\`；ffmpeg / ffprobe 优先使用程序同目录 `bin\` 内的文件，整个文件夹拷到 U 盘即可使用，删除即彻底卸载，不写注册表。
- **其它**：勾选式剧集列表、全选 / 全不选、实时进度条与日志、可中途停止、同名文件自动加序号避免覆盖、命令行自检（`--selftest`）。

## 运行环境与依赖

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows（界面使用 `vista` 主题，浏览器查找逻辑面向 Windows 路径；其它平台可运行但需自行调整浏览器路径） |
| Python | 3.7 及以上（源码运行方式） |
| 图形界面 | `tkinter`，Python 标准库，无需安装（部分 Linux 发行版需额外装系统包 `python3-tk`） |
| 第三方依赖 | `websocket-client`，用于与浏览器 CDP 通信（见 `requirements.txt`） |
| 浏览器 | 本机需安装 Microsoft Edge 或 Google Chrome（Windows 一般自带 Edge），用于解析央视频播放地址 |
| ffmpeg / ffprobe | **可选外部依赖**，仅央视网（tv.cctv.com）链接需要（HLS 合并、分辨率探测）。可安装并加入 PATH，或把 `ffmpeg.exe` / `ffprobe.exe` 放到程序同目录 `bin\` 下。央视频链接不依赖 ffmpeg。 |

> 本仓库不包含任何 ffmpeg / ffprobe 二进制文件，也不包含打包好的 exe，请按下文说明自行准备。

## 从源码运行

```bash
# 1. 获取代码
git clone https://github.com/breeze3000/yangshipin-downloader.git
cd yangshipin-downloader

# 2. 安装依赖
pip install -r requirements.txt

# 3. 启动图形界面
python src/ysp_downloader.py

# 4.（可选）命令行自检：检查依赖、浏览器、ffmpeg 及解析能力，不弹窗口
python src/ysp_downloader.py --selftest
```

自检输出会依次报告 `websocket-client` 是否可用、找到的浏览器路径、程序目录与便携模式、数据目录、ffmpeg / ffprobe 路径，并尝试对示例链接解析剧集。

## 打包成 exe / 绿色版

使用 PyInstaller 打包为单文件无控制台窗口的程序：

```bash
pip install pyinstaller

pyinstaller -F -w --hidden-import websocket -n 央视频下载器_v1.4 src/ysp_downloader.py
```

打包结果位于 `dist\` 目录。`--hidden-import websocket` 会把 websocket 及其子模块编进 PYZ 归档，运行时直接从归档导入，不依赖外部文件。

> **不要用 `--add-data` 把 site-packages 下的 websocket 目录整体收进包里。**
> 该目录中的 `__pycache__\*.pyc` 是 pip 安装时在构建机临时目录编译的，`co_filename` 里带着构建机绝对路径（含用户名），随 exe 分发后解包即可还原出目录结构。
> 经 `--hidden-import` 打进 PYZ 的模块，`co_filename` 会被规范化为纯文件名，不留路径痕迹。

制作绿色便携版：

1. 新建一个文件夹，例如 `央视频下载器_v1.4_绿色版\`；
2. 把 `dist\央视频下载器_v1.4.exe` 拷进去；
3. （可选，仅央视网链接需要）在该文件夹内新建 `bin\`，放入 `ffmpeg.exe` 与 `ffprobe.exe`；
4. 整个文件夹拷到任意位置（U 盘、D 盘、桌面均可）即可运行，首次运行自动创建 `ysp_data\` 与 `下载\`。

说明：`bin\` 目录可以随时删除，程序会改用系统 PATH 中的 ffmpeg；`ysp_data\` 与 `下载\` 只在运行时产生，不随仓库分发。

## 使用方法

1. 双击 `央视频下载器_v1.4.exe`（源码运行则执行 `python src/ysp_downloader.py`）。
2. 在浏览器打开目标视频页面，复制地址栏完整链接，粘贴到程序顶部输入框。
3. 选择清晰度（默认「自动（最高可用）」），点「解析」。
4. 解析完成后在剧集列表中点击第一列方框勾选需要的集数（可「全选 / 全不选」）。
5. 选择保存目录，点「开始下载」，观察进度条与日志；可随时点「停止」。
6. 下载完成后日志会显示文件名、体积与实际分辨率。

可用的测试链接（实测可识别多集，720P）：

- 《门捷列夫很忙》第一季：<https://www.yangshipin.cn/video/home?vid=z000087fbe8&cid=26z9v7i40q6sg9v>（可识别 5 集）
- 《门捷列夫很忙》第二季：<https://www.yangshipin.cn/video/home?vid=x000027tf9z&cid=3ltadn3ajukbmwj>（可识别 6 集）

首次使用可任选一条粘贴到输入框点解析，能正常列出剧集即说明环境无问题。央视网（tv.cctv.com）链接请从浏览器地址栏复制**完整**链接，不要截断查询参数。

更详细的操作说明、目录与注意事项见 [docs/使用说明.md](docs/使用说明.md)。

## 免责声明

- 本项目仅供**个人学习、研究与技术交流**使用。
- **不得**将本项目用于商业用途，或用于任何侵犯版权的内容分发。
- 所下载内容的版权归**央视及原权利人**所有，使用者须自行承担因使用本项目产生的全部合规与法律责任。
- 请**勿**将本项目用于绕过付费、会员或其他访问限制；本工具不提供、也不代为填写任何账号、密码或凭据，1080P 蓝光等会员内容不在支持范围内。
- 本项目通过本机浏览器与公开页面交互获取播放地址，未破解任何加密或数字版权保护机制；因官方页面结构调整、接口变更导致功能失效属正常现象，作者不承诺可用性。
- 使用本项目即表示你已阅读并同意上述条款；如不同意，请立即停止使用并删除本项目。

## 许可证

本项目基于 [MIT License](LICENSE) 开源，Copyright (c) 2026 breeze3000。

## 目录结构

```text
yangshipin-downloader/
├── src/
│   └── ysp_downloader.py     # 主程序源码（v1.4 单文件实现，含 GUI、CDP 抓流、央视网 HLS 下载）
├── docs/
│   └── 使用说明.md            # 面向使用者的详细说明（安装、使用、注意事项、测试地址）
├── README.md                 # 项目说明（本文件）
├── LICENSE                   # MIT 许可证
├── requirements.txt          # 第三方依赖（仅 websocket-client；tkinter 为标准库，ffmpeg 为可选外部依赖）
└── .gitignore                # 排除缓存、构建产物、exe、bin/、运行数据与下载文件
```

运行时生成（不纳入版本控制）：

```text
ysp_data/      # 运行数据：浏览器临时配置、缓存等
下载/           # 默认下载目录
bin/          # 可选：放置 ffmpeg.exe / ffprobe.exe
```
