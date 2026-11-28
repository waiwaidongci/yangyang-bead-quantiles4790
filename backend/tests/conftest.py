import sys
from pathlib import Path

# 让 `cd backend && pytest` 无需额外设置 PYTHONPATH 即可导入 src。
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
