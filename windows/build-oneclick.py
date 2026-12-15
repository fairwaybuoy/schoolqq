"""Build a Windows one-click ZIP using the verified runtime in an earlier ZIP."""

import argparse
import csv
import hashlib
import json
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

from oneclick.runtime_setup import SHA256, URL

REPO = Path(__file__).resolve().parents[1]
APP = Path('windows/oneclick')
ROOT = 'QQ群比赛与日程/'
PROGRAM = '程序文件/'
PYTHON = PROGRAM + 'python/'
PACKAGES = PYTHON + 'packages/'
MANIFEST = PROGRAM + 'MANIFEST.json'
ONLINE_HELP = '公开下载包首次启动会从 NapCat 上游下载约 124 MB 的登录组件，后续启动会直接使用本机组件。'

# Required by FastAPI, HTTPX, Uvicorn with h11, Pydantic and ZoneInfo on Windows.
DISTRIBUTIONS = {
    'annotated-types', 'anyio', 'certifi', 'click', 'colorama', 'fastapi', 'h11',
    'httpcore', 'httpx', 'idna', 'pydantic', 'pydantic-core', 'starlette',
    'typing-extensions', 'typing-inspection', 'tzdata', 'uvicorn',
}


def runtime_files(source, checksums):
    files = {name for name in checksums if name.startswith(PYTHON) and '/' not in name[len(PYTHON):]}
    missing = set(DISTRIBUTIONS)
    for metadata in sorted(checksums):
        if not metadata.startswith(PACKAGES) or not metadata.endswith('.dist-info/METADATA'):
            continue
        info = BytesParser().parsebytes(source.read(ROOT + metadata))
        name = info['Name'].lower().replace('_', '-')
        if name not in missing:
            continue
        missing.remove(name)
        record = metadata.removesuffix('METADATA') + 'RECORD'
        for entry, _, _ in csv.reader(source.read(ROOT + record).decode('utf-8').splitlines()):
            path = PurePosixPath(entry)
            # Wheel launch scripts outside packages and bytecode are not needed.
            if not path.is_absolute() and '..' not in path.parts and path.suffix != '.pyc':
                files.add(PACKAGES + path.as_posix())
    if missing:
        raise ValueError('基础包缺少依赖：' + '、'.join(sorted(missing)))
    return sorted(files)


def app_files():
    yield from [Path('LICENSE'), Path('app/__init__.py'), Path('app/dates.py'), Path('app/models.py')]
    yield from [APP / 'index.html', APP / 'phone.html', APP / 'qrcode-LICENSE.txt', APP / '组件开发.md']
    yield from sorted(path.relative_to(REPO) for path in (REPO / APP).glob('*.py'))
    yield from (path.relative_to(REPO) for path in sorted((REPO / APP / 'assets').iterdir())
                if path.is_file() and path.suffix in ('.css', '.js', '.png'))
    for name in ('pomodoro', 'timetable'):
        yield from (path.relative_to(REPO) for path in sorted((REPO / APP / name).iterdir())
                    if path.is_file() and path.suffix in {'.json', '.html', '.js', '.css', '.txt', '.md'})


def build(seed, output, full):
    with ZipFile(seed) as source:
        manifest = json.loads(source.read(ROOT + MANIFEST))
        seed_hashes = manifest['sha256']

        def read_seed(path):
            data = source.read(ROOT + path)
            if hashlib.sha256(data).hexdigest() != seed_hashes.get(path):
                raise ValueError(f'基础包校验失败：{path}')
            return data

        hashes = {}
        target = output.open('xb')
        try:
            with target, ZipFile(target, 'w', ZIP_DEFLATED, compresslevel=3) as archive:
                def add(path, data):
                    archive.writestr(ROOT + path, data)
                    hashes[path] = hashlib.sha256(data).hexdigest()

                add('双击启动.cmd', (REPO / APP / '双击启动.cmd').read_bytes())
                guide = (REPO / 'docs/windows-oneclick.html').read_text(encoding='utf-8')
                if full:
                    guide = guide.replace(ONLINE_HELP, '完整包已包含扫码登录组件。')
                add('使用说明.html', guide.encode('utf-8'))
                for path in app_files():
                    add(PROGRAM + 'school-qq-schedule-windows/' + path.as_posix(), (REPO / path).read_bytes())
                for path in runtime_files(source, seed_hashes):
                    add(path, read_seed(path))
                if full:
                    runtime = read_seed(PROGRAM + 'napcat/runtime.zip')
                    if hashlib.sha256(runtime).hexdigest() != SHA256:
                        raise ValueError('NapCat 与当前版本要求的校验值不同。')
                    add(PROGRAM + 'napcat/runtime.zip', runtime)
                    add(PROGRAM + 'napcat/NAPCAT-LICENSE.txt', read_seed(PROGRAM + 'napcat/NAPCAT-LICENSE.txt'))
                    add(PROGRAM + 'napcat/SOURCE.txt', f'Upstream asset: {URL}\nSHA-256: {SHA256}\n'.encode())
                contents = json.dumps({'runtime': manifest['runtime'], 'sha256': hashes}, ensure_ascii=False, indent=2)
                archive.writestr(ROOT + MANIFEST, contents.encode('utf-8'))
            with ZipFile(output) as archive:
                if archive.testzip() is not None:
                    raise ValueError('生成的压缩包校验失败。')
        except BaseException:
            output.unlink()
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('seed', type=Path, help='verified ZIP providing the embedded Python runtime')
    parser.add_argument('output', type=Path, help='new ZIP to create')
    parser.add_argument('--full', action='store_true', help='also include the verified NapCat archive from the seed')
    args = parser.parse_args()
    build(args.seed, args.output, args.full)
    print(f'{args.output.name} ({args.output.stat().st_size:,} bytes)')
