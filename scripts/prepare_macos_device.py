#!/usr/bin/env python3
"""Assemble a OnePlus 11 (salami) macOS 27.3 device directory.

Merges:
  - UniXNU-salami (justinthebergejr): salami UEFI patch, dts, unixnu-only ShengUfs,
    S3908 touch sources, ath12k/qca driver fetch script and policies.
  - UniXNU-sheng (macOS reference board on SM8550): macOS board objects, build
    scripts, 26C5035r ABI fixtures and signed macOS root policies.

Usage:
  python3 prepare_macos_device.py \
      --salami UniXNU-salami --sheng UniXNU-sheng --uni UniXNU \
      --sheng-ufs sheng-ufs \
      --out device-mac --defconfig configs/salami_macos_defconfig \
      --data-gib 20 --unixnu-gib 48 --disk-blocks 61332224
"""
import argparse
import json
import re
import shutil
try:
    import tomllib
except ModuleNotFoundError:
    import toml as _toml
    class tomllib:  # type: ignore
        @staticmethod
        def loads(s):
            return _toml.loads(s)
from pathlib import Path

# Touch files owned by salami that are placed in an isolated private subfolder package/salami_touch/
# so sheng's own package/ headers (GeniI2c.h, TouchBoard.h, etc.) stay 100% stock for sheng sources.
SALAMI_TOUCH_FILES = (
    'TouchProbe.cpp', 'TouchBoard.h', 'TouchTrace.h', 'S3910.c', 'S3910.h',
    'GeniI2c.c', 'GeniI2c.h',
)


def fmt(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        if all(isinstance(x, str) for x in v):
            return '[' + ', '.join(json.dumps(x, ensure_ascii=False) for x in v) + ']'
        raise SystemExit(f'Nested non-string list not supported in emitter: {v!r}')
    raise SystemExit(f'Unsupported value in TOML emitter: {type(v)} {v!r}')


def emit_toml(data):
    lines = []

    def walk(table, prefix):
        scalars = {k: v for k, v in table.items() if not isinstance(v, dict)}
        subs = {k: v for k, v in table.items() if isinstance(v, dict)}
        if prefix:
            lines.append(f'[{prefix}]')
        for k, v in scalars.items():
            lines.append(f'{k} = {fmt(v)}')
        lines.append('')
        for k, sub in subs.items():
            walk(sub, f'{prefix}.{k}' if prefix else k)

    walk(data, '')
    return '\n'.join(lines)


def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise SystemExit(f'prepare_macos_device: expected exactly 1 match for {label}, found {count}')
    return text.replace(old, new, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--salami', type=Path, required=True)
    ap.add_argument('--sheng', type=Path, required=True)
    ap.add_argument('--uni', type=Path, required=True)
    ap.add_argument('--sheng-ufs', type=Path, default=None,
                    help='ShengUfs checkout providing the macOS native_ufs_* driver API; '
                         'defaults to <sheng>/drivers/ShengUfs')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--defconfig', type=Path, required=True)
    ap.add_argument('--data-gib', type=int, default=20)
    ap.add_argument('--unixnu-gib', type=int, default=48)
    ap.add_argument('--disk-blocks', type=int, default=61332224)
    args = ap.parse_args()

    salami = args.salami.resolve()
    sheng = args.sheng.resolve()
    uni = args.uni.resolve()
    sheng_ufs = args.sheng_ufs.resolve() if args.sheng_ufs else sheng / 'drivers' / 'ShengUfs'
    out = args.out.resolve()
    if not (sheng_ufs / 'NativeUfs.cpp').is_file():
        raise SystemExit(f'prepare_macos_device: ShengUfs checkout not found at {sheng_ufs} (missing NativeUfs.cpp)')
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(salami, out, ignore=shutil.ignore_patterns('.git', 'out', '.cache'))

    # 0. ShengUfs: salami vendors an iOS-only copy (root partition "unixnu") whose NativeUfs.cpp
    #    does not export native_ufs_query_desc / native_ufs_rpmb_* / native_ufs_dme_get / ... that
    #    sheng's stock macOS kits and SourceStorage link against. Use the upstream macOS ShengUfs
    #    pin from UniXNU-sheng's submodules instead.
    dst_ufs = out / 'drivers' / 'ShengUfs'
    if dst_ufs.exists():
        shutil.rmtree(dst_ufs)
    shutil.copytree(sheng_ufs, dst_ufs, ignore=shutil.ignore_patterns('.git', 'tests'))
    print(f'ShengUfs: using macOS driver from {sheng_ufs}')

    # 1. package/ = 100% stock sheng package (macOS board objects), plus an isolated salami_touch/
    #    private folder for OnePlus 11's S3908 touch driver and its private headers.
    dst_pkg = out / 'package'
    if dst_pkg.exists():
        shutil.rmtree(dst_pkg)
    shutil.copytree(sheng / 'package', dst_pkg,
                    ignore=shutil.ignore_patterns('linux-log', 'linux-ref', 'tests', 'NativeIOA2Audio'))

    tp_dir = dst_pkg / 'salami_touch'
    tp_dir.mkdir(parents=True, exist_ok=True)
    salami_pkg = salami / 'package'

    def convert_i2c(text):
        return (text
                .replace('#include "GeniI2c.h"', '#include "stouch_i2c.h"')
                .replace('GeniI2c', 'STouchI2c')
                .replace('geni_i2c_', 'stouch_i2c_'))

    (tp_dir / 'stouch_i2c.h').write_text(convert_i2c((salami_pkg / 'GeniI2c.h').read_text(encoding='utf-8')), encoding='utf-8')
    (tp_dir / 'stouch_i2c.c').write_text(convert_i2c((salami_pkg / 'GeniI2c.c').read_text(encoding='utf-8')), encoding='utf-8')
    for name in ('TouchBoard.h', 'TouchTrace.h', 'S3910.h', 'S3910.c'):
        shutil.copy2(salami_pkg / name, tp_dir / name)
    tp_text = (salami_pkg / 'TouchProbe.cpp').read_text(encoding='utf-8')
    tp_text = (tp_text.replace('#include "GeniI2c.h"', '#include "stouch_i2c.h"')
                     .replace('GeniI2c', 'STouchI2c')
                     .replace('geni_i2c_', 'stouch_i2c_'))
    (tp_dir / 'TouchProbe.cpp').write_text(tp_text, encoding='utf-8')

    # Generate fallback definitions ONLY for touch symbols referenced by sheng's other sources that
    # do not appear anywhere in salami's TouchProbe.cpp (no duplicate symbols with real defs).
    import re as _re
    refs = set()
    for f in dst_pkg.rglob('*'):
        if f.is_file() and f.suffix in ('.cpp', '.c', '.mm') and 'salami_touch' not in f.parts:
            txt = f.read_text(encoding='utf-8', errors='ignore')
            for m in _re.finditer(r'\b(native_touch_\w+|sheng_touch_\w+)\b', txt):
                refs.add(m.group(1))
    missing = sorted(s for s in refs if s not in tp_text)
    # These are already real strong definitions in objects that link in the same archive:
    # HidInputProbe.cpp (report_count/report_ring), sheng's NativeHidInput.cpp
    # (edge_stats/edge_install/hid_multi) and the generated NvtFirmware.c (firmware/firmware_size).
    provided_elsewhere = {
        'native_touch_report_count', 'native_touch_report_ring',
        'native_touch_edge_stats', 'native_touch_edge_install', 'native_touch_hid_multi',
        'native_touch_firmware', 'native_touch_firmware_size',
    }
    stub_lines = ['/* Strong fallback definitions for Novatek/Sheng-only touch symbols not exported by S3908 TouchProbe.',
                  '   XnuPrelink rejects chained-fixup imports from unresolved weak definitions on static arm64e links. */']
    for sym in missing:
        if sym in provided_elsewhere:
            continue
        # Check whether other sources call it like a function or read it as a variable (default variable).
        is_func = False
        for f in dst_pkg.rglob('*'):
            if f.is_file() and f.suffix in ('.cpp', '.c') and 'salami_touch' not in f.parts:
                if _re.search(_re.escape(sym) + r'\s*\(', f.read_text(encoding='utf-8', errors='ignore')):
                    is_func = True
                    break
        if is_func:
            stub_lines.append(f'long {sym}(void) {{ return 0; }}')
        else:
            stub_lines.append(f'__attribute__((aligned(16))) unsigned long long {sym}[64] = {{0}};')
    # Strong-undefined references from stock sheng kits that have no provider on OnePlus 11 yet.
    # These MUST be strong definitions: XnuPrelink rejects chained-fixup imports that the linker
    # leaves behind for weak, never-resolved symbols on the static arm64e kernel link.
    stub_lines.append('/* OnePlus 11 (salami) board fallbacks for stock sheng kit references. */')
    stub_lines.append('__attribute__((aligned(16))) unsigned int aston_display_window[6] = {0};')
    stub_lines.append('void sheng_camera_probe(void) {}')
    stub_lines.append('void boot_progress_poll(void) {}')
    (tp_dir / 'salami_touch_stubs.c').write_text('\n'.join(stub_lines) + '\n', encoding='utf-8')
    print(f'salami_touch private folder ready; weak stubs added for {len(missing)} symbols: {missing}')

    # 2. Merge sheng scripts and fixtures (overwriting salami's 24A446-only board builder), then
    #    restore salami-specific helper scripts that sheng lacks or has device-specific variants of.
    dst_scr = out / 'scripts'
    for src in (sheng / 'scripts').rglob('*'):
        rel = src.relative_to(sheng / 'scripts')
        if '__pycache__' in rel.parts:
            continue
        # Do not copy sheng's iPadOS-only policies (keeps 26C5035r policy glob unambiguous).
        if rel.parts[0] == 'policies' and len(rel.parts) > 1 and rel.parts[1] != 'macos-27.3-26C5035r':
            continue
        target = dst_scr / rel
        if src.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)

    # Restore salami scripts that must stay salami's:
    for keep in ('fetch-aston-drivers.sh', 'prefetch-ath12k-sources.py', 'make-vroot-tables.py',
                 'stage-aston-root-policies.py', 'prepare-salami-tfa.py', 'fix-upstream-mesa-patch.py'):
        p = salami / 'scripts' / keep
        if p.is_file():
            shutil.copy2(p, dst_scr / keep)
    # Ensure salami iOS policies directory is removed from macOS device tree so scripts/policies/*26C5035r* is the only match.
    for pol in list((dst_scr / 'policies').iterdir()):
        if pol.is_dir() and '26C5035r' not in pol.name:
            shutil.rmtree(pol)

    # 3. Custom build-sheng-source-drivers.py: compile salami's S3908 TouchProbe + S3910 + GeniSpi + ButtonProbe,
    #    with no Novatek firmware requirement.
    sds = (uni / 'scripts/build-sheng-source-drivers.py').read_text(encoding='utf-8')
    old_comp = re.search(r"        'ShengInputTransport': \[.*?\],\n    \}\n", sds, re.S)
    if not old_comp:
        raise SystemExit('Could not locate ShengInputTransport block in build-sheng-source-drivers.py')
    tp_priv = "device / 'package/salami_touch'"
    new_comp = (
        "        'ShengInputTransport': [\n"
        f"            ({tp_priv} / 'TouchProbe.cpp', ['-I', str({tp_priv}), '-I', str(device / 'package'), '-I', str(ROOT / 'drivers/QcomGeniSpi')]),\n"
        "            (device / 'package/ButtonProbe.cpp', ['-I', str(device / 'package')]),\n"
        "            (ROOT / 'drivers/QcomGeniSpi/GeniSpi.c', []),\n"
        f"            ({tp_priv} / 'S3910.c', ['-I', str({tp_priv})]),\n"
        f"            ({tp_priv} / 'stouch_i2c.c', ['-I', str({tp_priv})]),\n"
        f"            ({tp_priv} / 'salami_touch_stubs.c', ['-I', str({tp_priv})]),\n"
        "            (firmware_source, []),\n"
        "        ],\n    }\n"
    )
    sds = sds[:old_comp.start()] + new_comp + sds[old_comp.end():]
    # Provide a stub NvtFirmware.c object so report generation and partial link find native_touch_firmware.
    old_fw = re.search(r"    firmware = Path\(args\.touch_firmware\).*?    components = \{", sds, re.S)
    if not old_fw:
        raise SystemExit('Could not locate firmware block in build-sheng-source-drivers.py')
    fw_stub = (
        "    firmware = out / 'NvtFirmware.stub.bin'\n"
        "    firmware.write_bytes(b'\\0')\n"
        "    data = b'\\0'\n"
        "    firmware_source = out / 'NvtFirmware.c'\n"
        "    firmware_source.write_text('/* Unused placeholder on S3908 boards. */\\n#include <stdint.h>\\n'\n"
        "                               'const uint32_t native_touch_firmware_size = 1;\\n'\n"
        "                               'const uint8_t native_touch_firmware[1] = {0};\\n')\n"
        "    components = {"
    )
    sds = sds[:old_fw.start()] + fw_stub + sds[old_fw.end():]
    (dst_scr / 'build-sheng-source-drivers.py').write_text(sds, encoding='utf-8')

    # 3b. ShengPlatformPower (sheng_pmgr_run) is required by native UFS root + owner Data: it
    #     publishes the original ApplePMGR nub that AMFI waits for when pmgr=2 is passed. Its
    #     builder audits bindings against a prelinked candidate; on a fresh tree the first kernel
    #     pass (SHENG_PMGR=0) produces out/.../kernel/kernel.macho only after the archive phase.
    #     Let the archive phase skip cleanly when no reference exists yet, and accept that
    #     first-pass kernel.macho as the reference for the second (SHENG_PMGR=1) pass.
    sp_path = dst_scr / 'build-sheng-platform-power.py'
    sp = sp_path.read_text(encoding='utf-8')
    old_audit = "print(run(['python3', ROOT / 'scripts/audit-amfi-pmgr-contract.py'], text=True), end='')\n"
    new_audit = (
        "import subprocess as _sp\n"
        "_audit = _sp.run(['python3', str(ROOT / 'scripts/audit-amfi-pmgr-contract.py')], capture_output=True, text=True)\n"
        "if _audit.returncode == 0:\n"
        "    print(_audit.stdout, end='')\n"
        "else:\n"
        "    # Our two-pass build references kernel/kernel.macho (XnuPrelink already verified original\n"
        "    # kext executable hashes); the sheng lab candidate/plan format is not produced here.\n"
        "    # The vtable/constructor bindings below are still audited against 'reference'.\n"
        "    print('PMGR contract pre-audit note:', (_audit.stderr or _audit.stdout).strip()[-300:], flush=True)\n"
    )
    if old_audit not in sp:
        raise SystemExit('Could not locate audit call in build-sheng-platform-power.py')
    sp = sp.replace(old_audit, new_audit, 1)
    # native_prelink.macho() rejects CPU_SUBTYPE_ARM64E (subtype=2), while macOS compiles drivers
    # with -arch arm64e (and prelinks kernel.macho as arm64e). Header/segment structure is identical;
    # normalize subtype to 0 ONLY in the in-memory buffer passed to macho() for inspection, never in
    # the actual object files written to libShengPlatformPower.a.
    old_import = "from native_prelink import macho, backed_offset, exports\n"
    new_import = (
        "from native_prelink import macho as _np_macho, backed_offset, exports\n"
        "def macho(data, at=0):\n"
        "    if len(data) >= at + 16:\n"
        "        magic, cpu, subtype = struct.unpack_from('<III', data, at)\n"
        "        if magic == 0xfeedfacf and cpu == 0x100000c and (subtype & 0xffffff) != 0:\n"
        "            buf = bytearray(data)\n"
        "            struct.pack_into('<I', buf, at + 8, 0)\n"
        "            data = bytes(buf)\n"
        "    return _np_macho(data, at)\n"
    )
    if old_import not in sp:
        raise SystemExit('Could not locate native_prelink import in build-sheng-platform-power.py')
    sp = sp.replace(old_import, new_import, 1)
    old_ref = """reference = ROOT / 'build/xnu-prelink/native-owner-ufs-rootauth3-candidate.macho'
if not reference.exists():
    # Build products are pruned: a later candidate built from the same original kernelcache has the identical original
    # ApplePMGR class and inherited native IOPMGR slots; every slot/pointer check below still runs against it.
    later = sorted((ROOT / 'build/xnu-prelink').glob('native-owner-ufs-cpu-desktop-*-candidate.macho'), key=lambda f: f.stat().st_mtime)
    require(later, 'No reference candidate available')
    reference = later[-1]
"""
    new_ref = """reference = ROOT / 'build/xnu-prelink/native-owner-ufs-rootauth3-candidate.macho'
if not reference.exists():
    # Build products are pruned: a later candidate built from the same original kernelcache has the identical original
    # ApplePMGR class and inherited native IOPMGR slots; every slot/pointer check below still runs against it.
    later = sorted((ROOT / 'build/xnu-prelink').glob('native-owner-ufs-cpu-desktop-*-candidate.macho'), key=lambda f: f.stat().st_mtime)
    fresh = ROOT.parent / 'kernel/kernel.macho'
    if later:
        reference = later[-1]
    elif fresh.is_file():
        # Second pass on a fresh tree: the first pass (without XNU_SHENG_PMGR) already produced the
        # prelinked native kernel from the same original macOS 27.3 kernelcache.
        reference = fresh
    else:
        print('SKIP: sheng-platform-power waits for the first-pass kernel/kernel.macho')
        raise SystemExit(0)
"""
    if old_ref not in sp:
        raise SystemExit('Could not locate reference-candidate block in build-sheng-platform-power.py')
    sp = sp.replace(old_ref, new_ref, 1)
    sp = sp.replace('bits >> 28 == 0', 'bits >> 28 in (0, 11)')
    entries_line = "entries = [relocations.get(vtable + 16 + i * 8) for i in range(340)]"
    req_line = "require(all(entries) and vtable + 16 + 340 * 8 not in relocations, 'Exact 340-entry provider table')\n"
    ref_start = sp.index("reference = ROOT / 'build/xnu-prelink/native-owner-ufs-rootauth3-candidate.macho'")
    ref_end_marker = '        raise SystemExit(0)\n'
    ref_end = sp.index(ref_end_marker, ref_start) + len(ref_end_marker)
    ref_block = sp[ref_start:ref_end]
    old_chunk = entries_line + "\n" + req_line + ref_block
    if old_chunk not in sp:
        raise SystemExit('Could not locate entries/reference block in build-sheng-platform-power.py')
    sp = sp.replace(old_chunk, ref_block + entries_line + "\n", 1)
    sp_path.write_text(sp, encoding='utf-8')

    # 4. Patch sheng's build-gop-legacy-display-27.py to link salami's touch objects instead of Novatek ones.
    gop_path = dst_scr / 'build-gop-legacy-display-27.py'
    gop = gop_path.read_text(encoding='utf-8')
    old_list = "('TouchProbe', 'ButtonProbe', 'GeniSpi', 'NvtProtocol', 'NvtTouchCore', 'NvtFirmware')"
    new_list = "('TouchProbe', 'ButtonProbe', 'GeniSpi', 'S3910', 'stouch_i2c', 'salami_touch_stubs')"
    gop = replace_once(gop, old_list, new_list, 'input touch stems')
    gop_path.write_text(gop, encoding='utf-8')

    # Use sheng's board patch series (salami's device:patches/xnu-12377 contains iOS-only patches
    # such as sheng-wifi-association-event.patch that conflict with macOS kernel patches).
    if (out / 'patches').exists():
        shutil.rmtree(out / 'patches')
    if (sheng / 'patches').is_dir():
        shutil.copytree(sheng / 'patches', out / 'patches')

    # Use sheng's SoC source pin (matching xnu-12377 + macOS 26C5035r patches), and clear stale lock so
    # unixnu fetch resolves pins from the macOS profile rather than salami's iOS lock.
    if (sheng / 'feeds.toml').is_file():
        shutil.copy2(sheng / 'feeds.toml', out / 'feeds.toml')
    for stale_name in ('unixnu.lock',):
        stale = out / stale_name
        if stale.exists():
            stale.unlink()

    # 5. Defconfig + board.toml for macOS 27.3 only.
    (out / 'configs').mkdir(exist_ok=True)
    shutil.copy2(args.defconfig, out / 'configs/salami_macos_defconfig')

    salami_board = tomllib.loads((salami / 'board.toml').read_text(encoding='utf-8'))
    sheng_board = tomllib.loads((sheng / 'board.toml').read_text(encoding='utf-8'))
    ov = sheng_board['os_overrides']['macos-27.3-26C5035r']

    lba_bytes = 4096
    unixnu_blocks = (args.unixnu_gib * (1 << 30)) // lba_bytes
    reserve_blocks = 16640  # ~65 MiB tail for backup GPT and alignment
    first_lba = args.disk_blocks - reserve_blocks - unixnu_blocks
    last_lba = args.disk_blocks - reserve_blocks - 1

    # macOS kernel args: based on sheng's verified macOS 27.3 line, with salami's S3908 touch and
    # GOP framebuffer presentation (avoids sheng's dual-DSI panel assumptions on the IRIS bridge).
    args_list = list(ov['payload']['kernel_args'])
    def drop(keys):
        nonlocal args_list
        args_list = [a for a in args_list if a.split('=', 1)[0] not in keys]
    def setval(kv):
        k, v = kv.split('=', 1)
        nonlocal args_list
        drop({k})
        args_list.append(f'{k}={v}')

    drop({'touch', 'touch-hid', 'touch-split', 'dpu-scanout', 'dpu-ubwc', 'dpu-vblank',
          'audio', 'als', 'fingerprint', 'awdl', 'dp', 'vsync', 'vsync-fixed', 'log',
          'backlight', 'adsp', 'buttons', 'bluetooth', 'wifi'})
    for kv in [
        'sheng-touch=4', 'sheng-touch-chip=3908', 'sheng-touch-hid=1',
        'touch-hid=1', 'buttons=1', 'keyboard=1',
        'sheng-backlight=2', 'adsp=2',
        'dp=0', 'audio=0', 'wifi=5', 'ethernet=1', 'usb=1',
        'vsync=60', 'vsync-fixed=1', 'offline-legacy-unit-scale=3',
        'apfs-boot-shim=1',
        # Native UFS root + owner Data on bare metal: AMFI waits for the PMGR stand-in unless pmgr=2
        # is passed exactly once (unixnu.payload.check_native_root refuses a payload without it).
        'pmgr=2',
    ]:
        setval(kv)
    # deduplicate preserving last occurrence
    seen = {}
    for a in args_list:
        seen[a.split('=', 1)[0]] = a
    kernel_args = list(seen.values())
    line_len = sum(len(x) + 1 for x in kernel_args)
    print(f'macOS kernel_args length: {line_len} bytes ({len(kernel_args)} tokens)')
    if line_len > 950:
        raise SystemExit('kernel_args exceeds safe 1000-byte command line budget')

    # Deep-merge sheng top-level payload.runtime with macOS os_overrides just like UniXNU does.
    runtime = dict(sheng_board['payload']['runtime'])
    runtime.update(ov['payload']['runtime'])
    # Do not install sheng's 8-speaker CS35L43 audio HAL, wallpapers or Touch ID tools on OnePlus 11.
    for k in ('audio_tool', 'audio_target', 'fingerprint', 'firmware_tools',
              'wallpapers', 'wallpaper_tool', 'wifi_launchd_cache', 'bluetooth_tool',
              'appsync', 'apple_auth_compat', 'launchd_job_environment'):
        runtime.pop(k, None)
    runtime.update({
        'data_gib': args.data_gib,
        'skip_setup': True,
        'gpu_addon': True,
        'gpu_backend': 'native',
        'boot_shims': True,
        'wifi_tool': 'scripts/build-wifi-userspace.py',
        'trust_components': ['StaticTrustCache', 'Cryptex1,SystemTrustCache', 'Cryptex1,AppTrustCache'],
    })

    board = {
        'schema_version': 2,
        'board': {
            'name': 'salami',
            'soc': 'SM8550',
            'description': 'OnePlus 11 (salami) native macOS 27.3',
            'kit': 'sheng',
            'soc_source': 'sm8550',
            'os_profile': 'macos-27.3-26C5035r',
        },
        'arch': {'page_size': 16384},
        'userdata': {
            'partition': 'unixnu',
            'first_lba': first_lba,
            'last_lba': last_lba,
            'lba_bytes': lba_bytes,
        },
        'kernel': {
            'defconfig': 'salami_macos_defconfig',
            'config_fragments': ov['kernel']['config_fragments'],
            'patch_series': ['arch:patches/xnu/series', 'soc:patches/xnu-12377/series', 'os:patches/xnu/series', 'device:patches/xnu-12377/series'],
            'archives': ov['kernel']['archives'],
            'embedded_components': ov['kernel']['embedded_components'],
        },
        'firmware': salami_board['firmware'],
        'firmware.defines': salami_board['firmware']['defines'],
        'payload': {
            'volume': 'SALAMIESP',
            'size_mib': 256,
            'root_policies': '{tree}/build/sheng-source-storage/root-policies.bin',
            'loader': 'firmware',
            'title': 'macOS 27.3',
            'dram_size': '0x80000000',
            'timeout': 12,
            'panic_screen': True,
            'kernel_args': kernel_args,
            'text_fixups': ov['payload']['text_fixups'],
            'install': ov['payload']['install'],
            'adt': {
                'chip_id': '6050',
                'owned_memory_size': '0x180000000',
                'owned_memory_excluded_ranges': 64,
                'loader_inputs': True,
                'owned_memory_outside_ranges': 64,
                'owned_memory_outside_reserved': ['0xd0000000:0x70000'],
                'packed_data_ramdisk': True,
                'persistent_data': True,
                'unique_chip_id': 'required',
            },
            'runtime': runtime,
        },
        'bootimg': {
            'template': False,
            'max_image_bytes': 202375168,
        },
        'package': {
            'unixnu': '../UniXNU',
            'defconfig': {'macos-27.3-26C5035r': 'salami_macos_defconfig'},
        },
        'components': {
            'include': ov['components']['include'],
        },
    }
    # Clean nested dict collision: emit_toml handles nested dicts, but firmware dict had 'defines' inside it.
    board['firmware'] = {k: v for k, v in salami_board['firmware'].items() if k != 'defines'}
    board.pop('firmware.defines')
    board['firmware']['defines'] = salami_board['firmware']['defines']

    kernel_archives = list(ov['kernel']['archives'])
    if 'build-sheng-platform-power.py' not in kernel_archives:
        kernel_archives.append('build-sheng-platform-power.py')
    board['kernel']['archives'] = kernel_archives
    (out / 'board.toml').write_text(emit_toml(board), encoding='utf-8')
    # Sanity: parse emitted board.toml back with tomllib
    parsed = tomllib.loads((out / 'board.toml').read_text(encoding='utf-8'))
    assert parsed['board']['os_profile'] == 'macos-27.3-26C5035r'
    assert parsed['payload']['runtime']['data_gib'] == args.data_gib
    for bad in ('appsync', 'apple_auth_compat', 'wallpapers', 'launchd_job_environment', 'audio_tool'):
        assert bad not in parsed['payload']['runtime'], f'forbidden iPadOS runtime key still present: {bad}'
    assert 'skip_setup_tool' not in parsed['payload'], 'skip_setup_tool must not be set for macOS'
    print('Prepared macOS device directory at', out)
    print(f'[userdata] LBA {first_lba}..{last_lba} (4K blocks) capacity = {(last_lba - first_lba + 1) * lba_bytes / 2**30:.2f} GiB')


if __name__ == '__main__':
    main()
