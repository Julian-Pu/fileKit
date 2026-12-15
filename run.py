"""开发环境启动脚本。

图形界面：``python run.py``
命令行：  ``python run.py scan D:\\照片 --ext jpg --min-size 5MB``
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from filekit.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
