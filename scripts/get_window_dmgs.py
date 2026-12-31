#!/usr/bin/env python3
"""Print resolved plain DMG paths for an OS profile's userdata windows.

Usage (run with cwd = UniXNU checkout):
  python3 get_window_dmgs.py -D <device_dir> --os <profile> OS SystemOS App

Maps logical window names to profile window components, extracts/decrypts the
IPSW member if not yet present (Ipsw.disk_image), and prints NAME=<abs path>.
"""
import argparse
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('-D', '--device', required=True)
parser.add_argument('--os', dest='os_name', default=None)
parser.add_argument('names', nargs='+')
ns, extra = parser.parse_known_args()

uni = Path.cwd()
sys.path.insert(0, str(uni / 'scripts'))
from unixnu import cli  # noqa: E402
from unixnu.config import Context  # noqa: E402
from unixnu.ipsw import Ipsw  # noqa: E402

argv = ['ipsw', 'info', '-D', ns.device]
if ns.os_name:
    argv += ['--os', ns.os_name]
args = cli.parser().parse_args(argv)
ctx = Context(args)
ctx.need_config()
ipsw = Ipsw(ctx)
windows = {w['name']: w['component'] for w in ctx.board.get('userdata', {}).get('windows', [])}
fallback = {'OS': 'OS', 'SystemOS': 'Cryptex1,SystemOS', 'App': 'Cryptex1,AppOS'}
for name in ns.names:
    component = windows.get(name, fallback[name])
    path = ipsw.disk_image(component)
    path = Path(path).resolve()
    print(f'RESOLVED {name}={path}', flush=True)
