"""Prepare the pinned Windows QQ/NapCat runtime on first launch."""
import hashlib
import http.client
import time
import urllib.error
import urllib.request
import zipfile
import shutil
from contextlib import contextmanager
from pathlib import PureWindowsPath
from tempfile import TemporaryFile

VERSION = '4.18.42'
URL = f'https://github.com/XingYunStar/NapCatQQ/releases/download/v{VERSION}/NapCat.Shell.Windows.Node.zip'
SIZE = 124162399
SHA256 = '77397ac38d66f46383e48f08f35d5f9d37ec575c22069f62d6c600e73b4521ed'
REQUIRED = ('node.exe', 'index.js', 'wrapper.node', 'QQNT.dll', 'napcat/napcat.mjs')


def has_runtime(directory):
    return all((directory / name).is_file() and (directory / name).stat().st_size > 0 for name in REQUIRED)


@contextmanager
def install_lock(file):
    import msvcrt
    with file.open('a+b') as guard:
        if guard.tell() == 0:
            guard.write(b'0')
            guard.flush()
        waiting = False
        while True:
            guard.seek(0)
            try:
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if exc.errno not in (11, 13, 36):
                    raise
                if not waiting:
                    print('另一个窗口正在准备组件，请稍候。', flush=True)
                    waiting = True
                time.sleep(1)
        try:
            yield
        finally:
            guard.seek(0)
            msvcrt.locking(guard.fileno(), msvcrt.LK_UNLCK, 1)


def download(archive):
    request = urllib.request.Request(URL, headers={'User-Agent': 'SchoolQQ-Windows'})
    digest = hashlib.sha256()
    size = last_step = 0
    with urllib.request.urlopen(request, timeout=45) as response:
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > SIZE:
                raise RuntimeError('下载文件大小异常，请重新启动。')
            archive.write(chunk)
            digest.update(chunk)
            step = size * 10 // SIZE
            if step > last_step:
                print(f'已下载 {step * 10}%', flush=True)
                last_step = step
    if size != SIZE or digest.hexdigest() != SHA256:
        raise RuntimeError('下载的组件校验失败，请重新启动。')
    archive.seek(0)


def prepare_runtime(bundled, local):
    if has_runtime(bundled):
        return bundled
    directory = local / 'components' / f'napcat-{VERSION}-{SHA256[:12]}'
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / '.complete'
    with install_lock(directory / '.install.lock'):
        if marker.is_file() and marker.read_text(encoding='ascii') == SHA256 and has_runtime(directory):
            return directory
        packaged = bundled / 'runtime.zip'
        try:
            with TemporaryFile(dir=directory) as archive:
                if packaged.is_file():
                    print('首次使用，正在安装随包提供的登录组件。', flush=True)
                    with packaged.open('rb') as source:
                        if hashlib.file_digest(source, 'sha256').hexdigest() != SHA256:
                            raise RuntimeError('随包登录组件校验失败，请重新解压完整包。')
                        source.seek(0)
                        shutil.copyfileobj(source, archive)
                    archive.seek(0)
                else:
                    print('首次使用，正在从 NapCat 上游下载 QQ 和登录组件（约 124 MB）。', flush=True)
                    download(archive)
                print('正在准备扫码登录…', flush=True)
                with zipfile.ZipFile(archive) as bundle:
                    for entry in bundle.infolist():
                        path = PureWindowsPath(entry.filename)
                        if path.anchor or '..' in path.parts or ':' in entry.filename:
                            raise RuntimeError('组件文件的路径无效。')
                    bundle.extractall(directory)
        except (OSError, urllib.error.URLError, http.client.HTTPException, zipfile.BadZipFile) as exc:
            raise RuntimeError('组件未安装完成。请检查网络和磁盘空间，再双击启动。') from exc
        if not has_runtime(directory):
            raise RuntimeError('登录组件不完整，请重新启动。')
        marker.write_text(SHA256, encoding='ascii')
    return directory
