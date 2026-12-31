from typing import Optional
from strawberry.types import Info

from app.core.security import decode_access_token
from app.models.user import User


async def get_current_user(info: Info) -> Optional[User]:
    """
    目前登入的使用者；未登入、token 無效或過期、帳號已停用時回傳 None。

    身分來自 Authorization header（HTTP）或 connectionParams（WebSocket），
    結果由 context 快取，同一個請求不論呼叫幾次都只查一次資料庫。
    """
    context = info.context
    if hasattr(context, "get_current_user"):
        return await context.get_current_user()

    # 直接呼叫 schema.execute、以 dict 當 context 的情況（教學用的 DataLoader 測試）：
    # 沒有 request 也就沒有 token，一律視為未登入
    request = context.get("request")
    authorization = request.headers.get("Authorization") if request else None
    if not authorization or not authorization.startswith("Bearer "):
        return None
    payload = decode_access_token(authorization[7:])
    user_id = payload.get("sub") if payload else None
    if not user_id:
        return None
    user = await context.get("db_session").get(User, int(user_id))
    if user is None or not user.is_active:
        return None
    return user


async def require_auth(info: Info) -> User:
    """
    要求認證的 decorator/helper function
    如果用戶未認證，拋出錯誤
    """
    user = await get_current_user(info)
    if not user:
        raise ValueError("Authentication required")
    return user


async def get_current_user_optional(info: Info) -> Optional[User]:
    """
    獲取當前用戶（如果已認證）
    如果未認證，返回 None 而不拋出錯誤
    """
    return await get_current_user(info)


async def authenticate_subscriber(info: Info) -> User:
    """
    訂閱開始時確認訂閱者身分，未登入或帳號已停用時拋出錯誤。

    訂閱會一直開到 WebSocket 斷線，這裡用獨立的 session 查完就把連線還給連線池，
    不沿用 context 的 session：否則每個訂閱者在收到第一個事件前都各占一條連線。
    """
    user_id = info.context.user_id
    if user_id is None:
        raise Exception("Authentication required")

    async with info.context.session_factory() as db:
        user = await db.get(User, user_id)

    if user is None or not user.is_active:
        raise Exception("Authentication required")
    return user
