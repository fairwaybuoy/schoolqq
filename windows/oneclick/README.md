# Windows 一键版

普通使用从 [GitHub 发布页](https://github.com/fairwaybuoy/schoolqq/releases) 下载 Windows x64 压缩包。解压后双击「双击启动」。完整步骤见压缩包内的「使用说明.html」。

首次启动会从 [NapCat 上游发布页](https://github.com/XingYunStar/NapCatQQ/releases/tag/v4.18.42) 下载 Windows Node 包。程序核对文件大小和 SHA-256 后，将组件保存在当前 Windows 用户的本地应用数据目录。浏览器随后打开扫码页面。群消息和确认记录只在本机处理。

## 从源码启动

使用 Windows x64 和 Python 3.12 或以上版本。在仓库根目录执行：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -X utf8 -B windows\oneclick\launcher.py
```
