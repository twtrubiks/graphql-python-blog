#!/usr/bin/env python3

"""
把後端的 GraphQL schema 匯出成 frontend/schema.graphql

前端的 Houdini 在產生型別（npm run codegen）與 build 時需要這個檔案。
把它納入版控，前端就不必等後端啟動才能 build（Docker build、CI 都用得到）。

改了後端的 schema（新增欄位、參數、型別）之後要重新匯出：

    cd backend
    python3 ../scripts/export-schema.py

忘記的話 backend/tests/test_schema_export.py 會失敗。
（Houdini 產生型別時會把這個檔案重新排序，內容相同只是順序不同，屬正常現象。）
不需要資料庫，也不需要啟動後端。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.graphql.schema import schema  # noqa: E402

SCHEMA_PATH = ROOT / "frontend" / "schema.graphql"


def render() -> str:
    return schema.as_str() + "\n"


if __name__ == "__main__":
    SCHEMA_PATH.write_text(render(), encoding="utf-8")
    print(f"✅ 已匯出 schema 到 {SCHEMA_PATH.relative_to(ROOT)}")
