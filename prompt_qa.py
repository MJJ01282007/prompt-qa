# -*- coding: utf-8 -*-
"""脚本式入口：`python prompt_qa.py check examples/`。

等价于 `python -m promptqa ...`，方便不想装包、直接拷目录来跑的人。
"""

import sys

from promptqa.cli import main

if __name__ == "__main__":
    sys.exit(main())
