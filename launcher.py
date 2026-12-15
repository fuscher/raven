"""PyInstaller 入口：包内使用相对导入，需在顶层脚本中调用 main。"""

import sys

from raven.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
