"""
GraphQL Blog Platform - 主應用程式入口
這是一個展示 GraphQL + Python 最佳實踐的教學專案

技術棧：
- FastAPI: 現代化的 Python Web 框架，支援異步和自動文檔生成
- Strawberry: Python GraphQL 函式庫，提供類型安全的 Schema 定義
- SQLAlchemy 2.0: 強大的 ORM，支援異步操作
- PostgreSQL: 關聯式資料庫

主要特色：
1. GraphQL API 設計模式
2. DataLoader 解決 N+1 查詢問題
3. WebSocket 支援即時通訊
4. JWT 認證機制
5. 異步處理提升效能
"""

import asyncio
from contextlib import asynccontextmanager
from typing import Optional, Any
from fastapi import FastAPI, Depends, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import HTTPConnection
from strawberry.fastapi import GraphQLRouter, BaseContext
from strawberry.subscriptions import GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.database import init_db, close_db, get_async_session, get_session_factory
from app.graphql.schema import schema
from app.graphql.dataloaders import DataLoaderContext
from app.graphql.stream_scope import current_stream_scope
from app.core.security import decode_access_token
from app.models.user import User

# 哨兵值，用於區分「未初始化」和「None」
_UNSET = object()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    應用程式生命週期管理
    - 啟動時：初始化資料庫連線池
    - 關閉時：清理資源，關閉連線

    使用 asynccontextmanager 確保資源正確管理
    """
    if settings.DEBUG:
        print("Initializing database...")
        await init_db()
        print("Database initialized!")
    yield
    await close_db()
    print("Database connection closed")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="GraphQL Blog Platform API",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class GraphQLContext(BaseContext):
    """
    自定義 GraphQL Context - GraphQL 請求的上下文物件

    Context 是 GraphQL 中的重要概念，每個請求都會創建一個 Context，
    用於在不同的 resolver 之間共享狀態和資源。

    主要功能：
    1. 資料庫連線管理：每個請求使用獨立的資料庫 session
    2. DataLoader 管理：解決 N+1 查詢問題的關鍵
    3. 用戶認證狀態：從 JWT token 提取用戶資訊
    4. 請求級別的快取：避免重複查詢
    """
    def __init__(self, db_session: AsyncSession, session_factory: async_sessionmaker[AsyncSession]):
        super().__init__()  # 設定 request / response 等屬性的初始值，GraphQLRouter 之後會填入
        self._db_session = db_session
        self.session_factory = session_factory  # 背景工作用，不能沿用請求結束就關閉的 db_session
        self._dataloaders = None  # 延遲初始化，提升效能
        self._user_id: Any = _UNSET  # 使用哨兵值區分「未初始化」和「None」
        self._current_user_task: Optional[asyncio.Future] = None  # 目前使用者只查一次

    def __getitem__(self, key: str) -> Any:
        """Support dictionary-style access for backward compatibility"""
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        """Support dictionary .get() method for backward compatibility"""
        # 不能用 getattr(self, key, default)：property 執行途中拋出的 AttributeError 也會被當成
        # 「沒有這個屬性」，例如建立 DataLoader 出錯時回傳 None，resolver 就悄悄改走逐筆查詢
        if key not in self.__dict__ and not hasattr(type(self), key):
            return default
        return getattr(self, key)

    @property
    def is_websocket(self) -> bool:
        """strawberry 會把 WebSocket 物件放進 self.request"""
        return isinstance(self.request, WebSocket)

    @property
    def db_session(self) -> AsyncSession:
        """
        HTTP：整個請求共用的 session。
        WebSocket：目前這個操作的 session，每送出一筆結果就釋放（見 app/graphql/stream_scope.py），
        不會一路占著連線池直到斷線。
        """
        scope = current_stream_scope()
        if scope is not None:
            return scope.db_session
        return self._db_session

    @property
    def dataloaders(self) -> DataLoaderContext:
        """
        延遲初始化 DataLoader

        DataLoader 是 Facebook 開發的模式，用於解決 GraphQL 的 N+1 查詢問題。
        它會自動批次處理和快取查詢，大幅提升效能。

        例如：查詢 10 篇文章的作者時，不會執行 10 次查詢，
        而是收集所有作者 ID，執行 1 次批次查詢。
        """
        # WebSocket：DataLoader 跟著操作的 session 走，每筆結果重新建立，不會讀到上一個事件的快取
        scope = current_stream_scope()
        if scope is not None:
            return scope.dataloaders
        if self._dataloaders is None:
            self._dataloaders = DataLoaderContext(self.db_session, self.user_id)
        return self._dataloaders

    async def get_current_user(self) -> Optional[User]:
        """
        目前登入的使用者（已停用或不存在的帳號回傳 None），同一個請求只查一次資料庫。

        權限類別會逐欄位呼叫（例如 users { email } 的每一筆 email 各檢查一次），
        沒有快取的話 50 個使用者就多 50 次查詢。
        存的是 task 而不是結果：同一層的欄位會同時解析，要讓它們等同一個查詢，而不是各自送出。
        """
        # WebSocket：跟著操作的 scope 走，每筆結果重新查，停用帳號才會即時生效
        holder = current_stream_scope() or self
        if holder._current_user_task is None:
            holder._current_user_task = asyncio.ensure_future(self._load_current_user())
        return await holder._current_user_task

    def set_current_user(self, user: User) -> None:
        """登入／註冊成功後，這個請求接下來就以該使用者的身分解析（例如回傳自己的 email）"""
        holder = current_stream_scope() or self
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        future.set_result(user)
        holder._current_user_task = future
        self._user_id = user.id

    async def _load_current_user(self) -> Optional[User]:
        user_id = self.user_id
        if user_id is None:
            return None
        user = await self.db_session.get(User, user_id)
        if user is None or not user.is_active:
            return None
        return user

    def _decode_user_id_from_authorization(self, authorization: Optional[str]) -> Optional[int]:
        """從 Authorization header 解碼用戶 ID"""
        if authorization and authorization.startswith("Bearer "):
            token = authorization[7:]
            try:
                payload = decode_access_token(token)
                if payload:
                    user_id = payload.get("sub")
                    if user_id:
                        return int(user_id)
            except Exception:
                pass
        return None

    @property
    def user_id(self) -> Optional[int]:
        """Get current user ID from request or websocket headers (cached)"""
        # 如果已解碼過，直接返回快取結果
        if self._user_id is not _UNSET:
            return self._user_id

        result: Optional[int] = None

        # WebSocket 連線：瀏覽器的 WebSocket API 無法自訂 headers，
        # graphql-ws 客戶端改以 connectionParams（connection_init payload）傳遞認證資訊
        if self.is_websocket:
            params = self.connection_params
            if isinstance(params, dict):
                authorization = params.get("Authorization") or params.get("authorization")
                result = self._decode_user_id_from_authorization(authorization)

        # HTTP 請求，或 WebSocket handshake headers（非瀏覽器客戶端的 fallback）
        # starlette 的 headers 查找不區分大小寫
        if result is None and self.request is not None:
            authorization = self.request.headers.get("Authorization")
            result = self._decode_user_id_from_authorization(authorization)

        # 快取結果
        self._user_id = result
        return result

async def get_context(
    connection: HTTPConnection,
    db_session: AsyncSession = Depends(get_async_session),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> GraphQLContext:
    """Create GraphQL context with database session"""
    if connection.scope["type"] == "http":
        # 同一個查詢的根欄位會同時執行、共用這個 session（例如用 alias 一次查兩個用戶）。
        # 還沒有連線時它們會同時建立連線，被 SQLAlchemy 拒絕（concurrent operations are not permitted）；
        # 先取得連線，之後同時送出的查詢由 asyncpg adapter 依序執行。
        # WebSocket 連線會維持很久，不預先占用連線池
        await db_session.connection()
    # Return the context - dataloaders will be initialized lazily
    return GraphQLContext(db_session, session_factory)

# 使用統一的 context getter
graphql_app = GraphQLRouter(
    schema,
    path="/graphql",
    graphql_ide="graphiql" if settings.DEBUG else None,
    context_getter=get_context,
    # strawberry 預設拒絕跨來源的 WebSocket 握手（瀏覽器的 WebSocket 不受 CORS 限制，
    # 任何網站的頁面都能連進來）。前端和後端不同來源（localhost:5173 → localhost:8000），
    # 要明確列出允許的來源，否則瀏覽器裡的訂閱全部被 403 擋掉。和 HTTP 的 CORS 用同一份清單。
    allowed_origins=settings.CORS_ORIGINS,
    subscription_protocols=[
        GRAPHQL_TRANSPORT_WS_PROTOCOL,
        GRAPHQL_WS_PROTOCOL,
    ]
)

app.include_router(graphql_app, prefix="")

@app.get("/")
async def root():
    return {
        "message": "GraphQL Blog API", 
        "graphql_endpoint": "/graphql",
        "graphql_playground": "/graphql" if settings.DEBUG else None
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy"}