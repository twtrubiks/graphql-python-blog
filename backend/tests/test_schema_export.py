"""
frontend/schema.graphql 要和後端的 schema 一致

這個檔案納入版控，前端 build 時直接使用（不必先啟動後端）。
後端改了 schema 卻沒有重新匯出的話，前端會照著舊的 schema 產生型別，
要到執行時才發現欄位不存在。
"""
from pathlib import Path

import pytest
from graphql import build_schema, lexicographic_sort_schema, print_schema

from app.graphql.schema import schema

SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "frontend" / "schema.graphql"


def normalized(sdl: str) -> str:
    """排序後再印出。Houdini 產生型別時會把檔案裡的型別與欄位重新排序，不能逐字比對"""
    return print_schema(lexicographic_sort_schema(build_schema(sdl)))


def test_frontend_schema_is_up_to_date():
    if not SCHEMA_PATH.exists():
        # 在只掛了 backend 目錄的容器裡跑測試時看不到 frontend/
        pytest.skip("找不到 frontend/schema.graphql")

    assert normalized(SCHEMA_PATH.read_text(encoding="utf-8")) == normalized(schema.as_str()), (
        "frontend/schema.graphql 已過期，請執行：cd backend && python3 ../scripts/export-schema.py"
    )
