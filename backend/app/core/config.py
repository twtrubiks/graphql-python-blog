import json
from urllib.parse import quote_plus
from typing import Annotated, Any, List
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from pydantic import field_validator, computed_field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True
    )

    PROJECT_NAME: str = "GraphQL Blog Platform"
    VERSION: str = "1.0.0"
    DEBUG: bool = True

    # 資料庫配置（單獨項目）
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "blog_user"
    DB_PASSWORD: str = "blog_password"
    DB_NAME: str = "blog_db"
    TEST_DB_NAME: str = "test_blog"

    SECRET_KEY: str = "your-secret-key-here-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080  # 7 天

    # NoDecode：環境變數交給下面的 validator 解析，否則 pydantic-settings 會先當成 JSON，
    # 逗號分隔的寫法會在啟動時直接失敗
    CORS_ORIGINS: Annotated[List[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8000",
        "http://192.168.85.157:5173",
        "http://172.21.0.1:5173",
        "http://172.20.0.1:5173",
        "http://172.22.0.1:5173",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Any) -> Any:
        """字串可以是逗號分隔（a, b）或 JSON 陣列（["a", "b"]）；其他型別交給 pydantic 檢查"""
        if isinstance(v, str):
            if v.startswith("["):
                return json.loads(v)
            return [i.strip() for i in v.split(",")]
        return v

    @computed_field
    @property
    def DATABASE_URL(self) -> str:
        """動態組合資料庫 URL，確保與獨立配置項同步"""
        # 帳號密碼要做 URL 編碼：密碼含 @ / : % 等字元時，直接串接會讓連線字串被解析錯
        return (
            f"postgresql://{quote_plus(self.DB_USER)}:{quote_plus(self.DB_PASSWORD)}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )


settings = Settings()