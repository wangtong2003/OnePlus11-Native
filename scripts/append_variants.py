#!/usr/bin/env python3
"""Append boot menu variants to a UniXNU payload.img FAT volume safely.

Preserves every existing entry (including install / data-reset entries), updates
[boot] timeout/default/rotate, and appends v-* copies of the main xnu entry with
edited kernel argument lines.

Usage:
  python3 append_variants.py payload.img --timeout 12 --default xnu \
      --variant 'v-id|Menu Title|key=val !dropkey'
"""
import argparse
import json
import os
import subprocess
import tempfile
import tomllib
from pathlib import Path


def fmt(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return '[' + ', '.join(json.dumps(x, ensure_ascii=False) for x in v) + ']'
    raise SystemExit(f'Unsupported TOML value: {v!r}')


def render_table(header, items):
    lines = [header]
    for k, v in items.items():
        if isinstance(v, dict):
            continue
        lines.append(f'{k} = {fmt(v)}')
    return '\n'.join(lines) + '\n\n'


def edit_args(line, edits):
    words = line.split()
    for edit in edits.split():
        if not edit:
            continue
        if edit.startswith('!'):
            key = edit[1:]
            words = [w for w in words if w.split('=', 1)[0] != key]
        else:
            key = edit.split('=', 1)[0]
            if any(w.split('=', 1)[0] == key for w in words):
                words = [edit if w.split('=', 1)[0] == key else w for w in words]
            else:
                words.append(edit)
    out = ' '.join(words)
    if len(out) > 980:
        raise SystemExit(f'Boot line too long ({len(out)} bytes, limit ~1000): {out}')
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument('image', type=Path)
    p.add_argument('--timeout', type=int, default=12)
    p.add_argument('--default', default='xnu')
    p.add_argument('--variant', action='append', default=[])
    args = p.parse_args()

    env = dict(os.environ, MTOOLS_SKIP_CHECK='1', TZ='UTC')
    raw = subprocess.run(['mtype', '-i', str(args.image), '::/EFI/UniXNU/unixnu.toml'],
                         env=env, check=True, capture_output=True).stdout
    data = tomllib.loads(raw.decode('utf-8'))
    entries = data.get('entry', [])
    main_entry = next((e for e in entries if e.get('id') == 'xnu'), entries[0] if entries else None)
    if main_entry is None:
        raise SystemExit('No [entry] found in unixnu.toml')

    boot = dict(data.get('boot', {}))
    boot.update(timeout=args.timeout, default=args.default)
    boot['rotate'] = 0

    new_entries = [e for e in entries if not str(e.get('id', '')).startswith('v-')]
    for spec in args.variant:
        vid, title, edits = spec.split('|', 2)
        entry = {k: v for k, v in main_entry.items()
                 if k not in ('id', 'title', 'args', 'confirm', 'confirm_titles', 'confirm_args', 'default')}
        entry['id'] = vid
        entry['title'] = title
        entry['type'] = main_entry.get('type', 'xnu')
        entry['args'] = edit_args(main_entry.get('args', ''), edits)
        new_entries.append(entry)

    lines = [f'version = {fmt(data.get("version", 1))}\n\n']
    lines.append(render_table('[boot]', boot))
    if isinstance(data.get('ui'), dict):
        lines.append(render_table('[ui]', data['ui']))
    if isinstance(data.get('kits'), dict):
        lines.append(render_table('[kits]', data['kits']))
    for entry in new_entries:
        # Emit scalar/list fields first, then inline simple sub-tables if any exist.
        simple = {k: v for k, v in entry.items() if not isinstance(v, dict)}
        lines.append(render_table('[entry]', simple))
        for k, v in entry.items():
            if isinstance(v, dict):
                lines.append(render_table(f'[entry.{k}]', v))

    text = ''.join(lines)
    with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False, encoding='utf-8') as tf:
        tf.write(text)
        tmp = tf.name
    try:
        subprocess.run(['mcopy', '-o', '-i', str(args.image), tmp, '::/EFI/UniXNU/unixnu.toml'],
                       env=env, check=True)
    finally:
        os.unlink(tmp)
    print(text[:1500])
    print(f'Wrote {len(new_entries)} menu entries (timeout={args.timeout}, default={args.default})')


if __name__ == '__main__':
    main()
