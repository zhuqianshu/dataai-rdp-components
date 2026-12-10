#!/usr/bin/env python3
"""在 macOS 上用 mingw-w64 交叉编译带补丁的 Windows 版 FreeRDP（wfreerdp.exe），并打成 zip。

产物：artifacts/freerdp-<ver>-rdp2tcp<patch>-win32-x64.tar.gz，内含
  freerdp/bin/wfreerdp.exe + 依赖 DLL、freerdp/manifest.json、补丁、许可证。
和 macOS 包同一个布局（顶层目录 freerdp/），应用里按 manifest.name 校验。

前置：brew install mingw-w64 cmake；.deps/FreeRDP 已按 freerdp-rdp2tcp-connect-order.patch 打补丁。
所有中间文件都在 .deps/win/ 下，不碰系统目录。
用法：python3 package_freerdp_windows.py [--rebuild]
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEPS = ROOT / '.deps'
WIN = DEPS / 'win'
SRC = DEPS / 'FreeRDP'
PATCH = ROOT / 'freerdp-rdp2tcp-connect-order.patch'
OUT_DIR = ROOT / 'artifacts'
PATCH_REVISION = 2  # 2：改用 FreeRDP 内置 RC4/MD4（revision 1 依赖 OpenSSL legacy 模块，包里没带，许可证阶段 Failed to allocate RC4）
PREFIX = WIN / 'prefix'
INSTALL = WIN / 'freerdp-install'
BUILD = WIN / 'freerdp-build'
CROSS = 'x86_64-w64-mingw32-'
OPENSSL = 'openssl-3.0.15'
ZLIB = 'zlib-1.3.1'
# macOS 默认用 Homebrew 的路径；在 Linux（GitHub Actions）上用 MINGW_LIB / MINGW_GCC_LIB 指定
MINGW_LIB = Path(os.environ.get('MINGW_LIB', '/opt/homebrew/opt/mingw-w64/toolchain-x86_64/x86_64-w64-mingw32'))
# libgcc_s_seh-1.dll 所在目录；缺省沿用 MINGW_LIB/lib
MINGW_GCC_LIB = Path(os.environ.get('MINGW_GCC_LIB', str(MINGW_LIB / 'lib')))
# 随包带的运行库：编译器运行时 + OpenSSL + zlib
RUNTIME_DLLS = ['libgcc_s_seh-1.dll', 'libwinpthread-1.dll', 'libssl-3-x64.dll', 'libcrypto-3-x64.dll', 'zlib1.dll']


def run(*cmd, cwd=None, log=None):
    cmd = [str(c) for c in cmd]
    print('+', ' '.join(cmd[:6]), '...' if len(cmd) > 6 else '')
    out = open(log, 'w') if log else None
    try:
        subprocess.run(cmd, check=True, cwd=cwd, stdout=out, stderr=subprocess.STDOUT if out else None)
    finally:
        if out:
            out.close()


def fetch(url, dest):
    if not dest.exists():
        print('下载', url)
        urllib.request.urlretrieve(url, dest)


def build_openssl():
    if (PREFIX / 'lib' / 'libssl.dll.a').exists():
        return
    tar = WIN / 'openssl.tar.gz'
    fetch(f'https://github.com/openssl/openssl/releases/download/{OPENSSL}/{OPENSSL}.tar.gz', tar)
    run('tar', 'xzf', tar, '-C', WIN)
    src = WIN / OPENSSL
    run('./Configure', 'mingw64', f'--cross-compile-prefix={CROSS}', 'no-asm', 'no-tests', 'shared',
        f'--prefix={PREFIX}', '--libdir=lib', cwd=src, log=WIN / 'openssl-config.log')
    run('make', '-j8', 'build_libs', cwd=src, log=WIN / 'openssl-build.log')
    run('make', 'install_dev', cwd=src, log=WIN / 'openssl-install.log')
    (PREFIX / 'bin').mkdir(parents=True, exist_ok=True)
    for dll in ('libssl-3-x64.dll', 'libcrypto-3-x64.dll'):
        shutil.copy2(src / dll, PREFIX / 'bin' / dll)


def build_zlib():
    if (PREFIX / 'lib' / 'libz.dll.a').exists():
        return
    tar = WIN / 'zlib.tar.gz'
    fetch(f'https://github.com/madler/zlib/releases/download/v1.3.1/{ZLIB}.tar.gz', tar)
    run('tar', 'xzf', tar, '-C', WIN)
    src = WIN / ZLIB
    run('make', '-f', 'win32/Makefile.gcc', f'PREFIX={CROSS}', '-j8', cwd=src, log=WIN / 'zlib-build.log')
    for sub in ('include', 'lib', 'bin'):
        (PREFIX / sub).mkdir(parents=True, exist_ok=True)
    for f in ('zlib.h', 'zconf.h'):
        shutil.copy2(src / f, PREFIX / 'include' / f)
    for f in ('libz.a', 'libz.dll.a'):
        shutil.copy2(src / f, PREFIX / 'lib' / f)
    shutil.copy2(src / 'zlib1.dll', PREFIX / 'bin' / 'zlib1.dll')


def build_freerdp(rebuild):
    toolchain = WIN / 'toolchain.cmake'
    toolchain.write_text(
        'set(CMAKE_SYSTEM_NAME Windows)\nset(CMAKE_SYSTEM_PROCESSOR x86_64)\n'
        f'set(CMAKE_C_COMPILER {CROSS}gcc)\nset(CMAKE_CXX_COMPILER {CROSS}g++)\nset(CMAKE_RC_COMPILER {CROSS}windres)\n'
        f'set(CMAKE_FIND_ROOT_PATH {PREFIX} {MINGW_LIB})\n'
        'set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)\nset(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)\n'
        'set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)\n')
    if rebuild:
        shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(exist_ok=True)
    if not (BUILD / 'CMakeCache.txt').exists():
        run('cmake', '-G', 'Unix Makefiles', f'-DCMAKE_TOOLCHAIN_FILE={toolchain}', '-DCMAKE_BUILD_TYPE=Release',
            f'-DCMAKE_INSTALL_PREFIX={INSTALL}', f'-DOPENSSL_ROOT_DIR={PREFIX}',
            f'-DZLIB_INCLUDE_DIR={PREFIX / "include"}', f'-DZLIB_LIBRARY={PREFIX / "lib" / "libz.dll.a"}',
            '-DBUILD_SHARED_LIBS=ON', '-DWITH_SERVER=OFF', '-DWITH_SAMPLE=OFF', '-DWITH_CLIENT_SDL=OFF',
            '-DWITH_FFMPEG=OFF', '-DWITH_SWSCALE=OFF',
            # 只关 libusb 依赖的 USB 重定向。别关 rdpsnd/audin 等：FreeRDP 默认会加载 rdpsnd，缺了会在预连接阶段直接失败
            '-DCHANNEL_URBDRC=OFF',
            '-DCHANNEL_RDP2TCP=ON', '-DCHANNEL_RDP2TCP_CLIENT=ON',
            '-DWITH_WIN_CONSOLE=ON', '-DWITH_WINPR_TOOLS=OFF', '-DBUILD_TESTING=OFF', '-DWITH_MANPAGES=OFF',
            '-DWITH_CCACHE=OFF', '-DWITH_PROGRESS_BAR=OFF', '-DWITH_JSONC_REQUIRED=OFF',
            # 许可证阶段要用 RC4（NTLM 也用）。OpenSSL 3 把 RC4/MD4 放在 legacy 模块里，包里没有它，申请会失败。
            # 用 FreeRDP 内置实现，和 macOS 包一致。
            '-DWITH_INTERNAL_RC4=ON', '-DWITH_INTERNAL_MD4=ON',
            # mingw 没有 dlfcn.h：关掉回溯（只影响崩溃时的栈打印）
            '-DUSE_UNWIND=OFF', '-DUSE_EXECINFO=OFF',
            # GCC 15 默认把指针类型不兼容当错误，mingw 头文件与 FreeRDP 3.17 有小差异
            '-DCMAKE_C_FLAGS=-Wno-error=incompatible-pointer-types -Wno-error=int-conversion',
            '-DCMAKE_POLICY_VERSION_MINIMUM=3.5', SRC, cwd=BUILD, log=WIN / 'freerdp-cmake.log')
    run('make', '-j8', cwd=BUILD, log=WIN / 'freerdp-build.log')
    run('make', 'install', cwd=BUILD, log=WIN / 'freerdp-install.log')
    # make install 不装 wfreerdp 的客户端库，手动补上
    shutil.copy2(BUILD / 'client' / 'Windows' / 'libwfreerdp-client3.dll', INSTALL / 'bin')


def dlls_needed(path):
    out = subprocess.run([f'{CROSS}objdump', '-p', str(path)], capture_output=True, text=True, check=True).stdout
    return [line.split('DLL Name:')[1].strip() for line in out.splitlines() if 'DLL Name:' in line]


def main():
    if sys.platform not in ('darwin', 'linux'):
        raise SystemExit('只能在 macOS 或 Linux 上运行（用 mingw-w64 交叉编译）')
    if not shutil.which(f'{CROSS}gcc') or not shutil.which('cmake'):
        raise SystemExit('缺少 mingw-w64 或 cmake：brew install mingw-w64 cmake')
    WIN.mkdir(parents=True, exist_ok=True)
    build_openssl()
    build_zlib()
    build_freerdp('--rebuild' in sys.argv)

    version = '3.17.2'
    name = f'freerdp-{version}-rdp2tcp{PATCH_REVISION}-win32-x64'
    source_rev = subprocess.run(['git', '-C', str(SRC), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()

    stage = WIN / 'stage' / 'freerdp'
    shutil.rmtree(stage.parent, ignore_errors=True)
    (stage / 'bin').mkdir(parents=True)
    for f in ('wfreerdp.exe', 'libfreerdp3.dll', 'libfreerdp-client3.dll', 'libwfreerdp-client3.dll', 'libwinpr3.dll'):
        shutil.copy2(INSTALL / 'bin' / f, stage / 'bin' / f)
    runtime_sources = {'libgcc_s_seh-1.dll': MINGW_GCC_LIB / 'libgcc_s_seh-1.dll', 'libwinpthread-1.dll': Path(os.environ.get('MINGW_PTHREAD_DLL', str(MINGW_LIB / 'bin' / 'libwinpthread-1.dll')))}
    for dll in RUNTIME_DLLS:
        shutil.copy2(runtime_sources.get(dll, PREFIX / 'bin' / dll), stage / 'bin' / dll)

    # 验证：包里每个 DLL 的非系统依赖都在包里，没有漏带
    shipped = {p.name.lower() for p in (stage / 'bin').iterdir()}
    system = ('api-ms-', 'kernel32', 'user32', 'gdi32', 'shell32', 'shlwapi', 'msvcrt', 'advapi32', 'ws2_32', 'ole32', 'oleaut32',
              'crypt32', 'bcrypt', 'ncrypt', 'ntdll', 'winmm', 'iphlpapi', 'secur32', 'credui', 'msimg32', 'wtsapi32', 'dbghelp',
              'userenv', 'netapi32', 'setupapi', 'imm32', 'comdlg32', 'comctl32', 'shcore', 'normaliz', 'rpcrt4', 'version',
              'winhttp', 'wininet', 'cabinet', 'uxtheme', 'dwmapi', 'gdiplus', 'mpr', 'psapi', 'ucrtbase', 'winspool', 'wldap32')
    missing = []
    for p in sorted((stage / 'bin').iterdir()):
        if p.suffix.lower() not in ('.exe', '.dll'):
            continue
        for dep in dlls_needed(p):
            if dep.lower() not in shipped and not dep.lower().startswith(system):
                missing.append(f'{p.name} -> {dep}')
    if missing:
        raise SystemExit('包里缺少依赖:\n  ' + '\n  '.join(missing))

    shutil.copyfile(PATCH, stage / 'freerdp-rdp2tcp-connect-order.patch')
    for license_file in ('LICENSE', 'LICENSE.txt'):
        if (SRC / license_file).is_file():
            shutil.copyfile(SRC / license_file, stage / 'FreeRDP-LICENSE.txt')
            break
    manifest = {'name': name, 'freerdp': version, 'freerdp_source': source_rev, 'patch_revision': PATCH_REVISION,
                'arch': 'x64', 'platform': 'win32', 'binary': 'bin/wfreerdp.exe',
                'libraries': sorted(p.name for p in (stage / 'bin').glob('*.dll'))}
    (stage / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    (stage / 'NOTICE.txt').write_text(
        'FreeRDP (Apache-2.0) with the bundled rdp2tcp start-order patch; source: https://github.com/FreeRDP/FreeRDP\n'
        f'revision {source_rev}, patch: freerdp-rdp2tcp-connect-order.patch\n'
        f'Cross-compiled with mingw-w64. Bundled: {OPENSSL} (Apache-2.0), {ZLIB} (zlib license), libgcc runtime and winpthreads (MIT).\n', encoding='utf-8')

    OUT_DIR.mkdir(exist_ok=True)
    archive = OUT_DIR / f'{name}.tar.gz'
    archive.unlink(missing_ok=True)
    with tarfile.open(archive, 'w:gz', compresslevel=9) as tar:
        tar.add(stage, arcname='freerdp', filter=lambda t: (setattr(t, 'uid', 0), setattr(t, 'gid', 0), t)[2])
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (OUT_DIR / f'{archive.name}.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
    print(f'Created: {archive} ({archive.stat().st_size / 1e6:.1f} MB)')
    print(f'SHA-256: {digest}')
    print(f'size: {archive.stat().st_size}')


if __name__ == '__main__':
    main()
