"""空投箱入口：与 `python -m airbox.main` 等价，便于直接运行本文件。"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from airbox.main import main  # noqa: E402

if __name__ == "__main__":
    main()
