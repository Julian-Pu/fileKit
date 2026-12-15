"""统一入口：带参数走命令行，不带参数启动图形界面。"""

from __future__ import annotations

import sys


def main() -> int:
    args = sys.argv[1:]
    if args and not args[0].startswith("-psn"):
        from .cli import main as cli_main

        return cli_main(args)
    from .ui.app import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
