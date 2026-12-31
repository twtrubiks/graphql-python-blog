"""
WebSocket 上的資料庫 session 管理

HTTP 請求「一個請求一個 session」，請求結束就把連線還給連線池。
WebSocket 不一樣：context 在連線建立時只產生一次，之後這條連線上的每個查詢、
每個訂閱事件都共用它。如果 session 也跟著 context 活到斷線，會有兩個問題：

1. 占住連線池：session 第一次查詢後就一直握著資料庫連線（idle in transaction），
   直到 WebSocket 關閉。連線池只有 30 條，30 個開著分頁的訪客就能讓整個網站卡死。
2. 資料過期：DataLoader 會快取結果，同一條連線收到的第二個事件會拿到第一個事件時的舊資料
   （例如 commentAdded 的 post.totalComments 永遠不變）。

做法：WebSocket 上的每個操作（operation）有自己的 StreamScope，
session 與 DataLoader 在需要時才建立，每送出一筆結果就釋放，下一筆結果重新建立。
"""
from contextvars import ContextVar
from typing import AsyncIterator, Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from strawberry.extensions import SchemaExtension

from app.graphql.dataloaders import DataLoaderContext


class StreamScope:
    """一個 WebSocket 操作目前使用的 session 與 DataLoader"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], user_id: Optional[int]):
        self._session_factory = session_factory
        self._user_id = user_id
        self._session: Optional[AsyncSession] = None
        self._dataloaders: Optional[DataLoaderContext] = None
        self._current_user_task = None  # 見 GraphQLContext.get_current_user

    @property
    def db_session(self) -> AsyncSession:
        if self._session is None:
            self._session = self._session_factory()
        return self._session

    @property
    def dataloaders(self) -> DataLoaderContext:
        if self._dataloaders is None:
            self._dataloaders = DataLoaderContext(self.db_session, self._user_id)
        return self._dataloaders

    async def release(self) -> None:
        """關閉 session（連線回到連線池）並丟掉 DataLoader 的快取"""
        session, self._session, self._dataloaders = self._session, None, None
        self._current_user_task = None
        if session is not None:
            await session.close()


# 每個 WebSocket 操作由各自的 asyncio task 執行，ContextVar 的值是 task 各自獨立的，
# 同一條連線上同時進行的多個訂閱因此不會拿到彼此的 session
_current_scope: ContextVar[Optional[StreamScope]] = ContextVar("stream_scope", default=None)


def current_stream_scope() -> Optional[StreamScope]:
    """目前這個 WebSocket 操作的 StreamScope；HTTP 請求回傳 None"""
    return _current_scope.get()


class ReleaseDatabaseAfterStreamResult(SchemaExtension):
    """WebSocket 上每送出一筆結果，就把資料庫連線還給連線池"""

    async def on_operation(self) -> AsyncIterator[None]:
        context = self.execution_context.context
        scope: Optional[StreamScope] = None
        if getattr(context, "is_websocket", False):
            scope = StreamScope(context.session_factory, context.user_id)
            _current_scope.set(scope)
        try:
            yield
        finally:
            if scope is not None:
                await scope.release()

    async def on_stream_result(self, result) -> AsyncIterator[None]:
        # yield 之前：結果已經解析完成、即將送出；yield 之後：已經送出，準備等下一筆
        yield
        scope = _current_scope.get()
        if scope is not None:
            await scope.release()
