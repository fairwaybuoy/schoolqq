# Windows 一键版

普通使用从 [GitHub 发布页](https://github.com/fairwaybuoy/schoolqq/releases) 下载 Windows x64 压缩包。解压后双击「双击启动」。完整步骤见压缩包内的「使用说明.html」。

公开包首次启动会准备 QQ 登录组件，并打开班讯首页。在首页点「比赛」或「日程」后扫码。群消息和确认记录只在本机处理。

## 从源码启动

使用 Windows x64 和 Python 3.12 或以上版本。在仓库根目录执行：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -X utf8 -B windows\oneclick\launcher.py
```

## 修改功能

| 要修改的功能 | 文件 |
| --- | --- |
| 启动程序、浏览器入口 | [launcher.py](launcher.py)、[runtime_setup.py](runtime_setup.py) |
| QQ 连接、群消息翻页 | [napcat.py](napcat.py) |
| 选群、读取进度、确认通知 | [workflow.py](workflow.py) |
| 从群消息识别比赛、日程和日期 | [notices.py](notices.py) |
| 通知的日期筛选、排序和过期规则 | [notice-dates.js](assets/notice-dates.js) |
| 通知页面 | [index.html](index.html)、[app.js](assets/app.js)、[style.css](assets/style.css) |
| 本机组件导入、启用和保存 | [components.py](components.py)、[components.js](assets/components.js) |

制作独立组件可参阅[组件开发说明](组件开发.md)。页面脚本和样式放在 `assets`，被页面引用后即可使用，打包时会自动收录该目录的 `.js` 和 `.css`。

## 打包

在仓库根目录运行 [打包脚本](../build-oneclick.py)。第一个路径是已经校验过的完整包，用于提供内置 Python 和 QQ 登录组件。第二个路径是要生成的压缩包。

```powershell
py -3 -X utf8 windows\build-oneclick.py "现有完整包.zip" "班讯-Windows-新版本.zip" --full
```

省略 `--full` 可生成首次启动时下载 NapCat 的公开包。打包脚本会校验所复用文件，并读取本次源码。解压新包后，分别检查扫码和番茄钟。
