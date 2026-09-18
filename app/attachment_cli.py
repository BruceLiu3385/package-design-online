"""Read-only compatibility entry point for existing Codex conversations."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.attachments import read_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('path')
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--limit', type=int, default=12000)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    relative = Path(args.path)
    if relative.is_absolute() or not relative.parts or relative.parts[0] != 'source' or '..' in relative.parts:
        raise ValueError('只允许当前项目的 source 附件')
    file = root / relative
    if any(p.is_symlink() for p in [file, *file.parents] if p != root and p.is_relative_to(root)):
        raise ValueError('不允许符号链接')
    file = file.resolve()
    if not file.is_relative_to(root / 'source') or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError('附件路径不可用')
    print(json.dumps(read_file(file, relative.as_posix(), args.offset, args.limit), ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'status': 'unreadable', 'note': str(exc)}, ensure_ascii=False))
        sys.exit(1)
