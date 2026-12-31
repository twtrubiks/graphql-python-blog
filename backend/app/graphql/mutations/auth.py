import re
from typing import Optional

import strawberry
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from app.core.security import DUMMY_PASSWORD_HASH, MAX_PASSWORD_BYTES
from app.models.user import User
from app.services.auth import AuthService
from app.graphql.types.user import UserType


@strawberry.type
class AuthPayload:
    user: UserType
    token: str


def validate_email(email: str) -> bool:
    """驗證 email 格式"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None


def validate_password(password: str) -> Optional[str]:
    """驗證密碼強度，回傳錯誤訊息；符合規則時回傳 None"""
    if len(password) < 8:
        return "Password must be at least 8 characters long"
    if not re.search(r'[A-Z]', password):
        return "Password must contain at least one uppercase letter"
    if not re.search(r'[a-z]', password):
        return "Password must contain at least one lowercase letter"
    if not re.search(r'\d', password):
        return "Password must contain at least one number"
    # bcrypt 的上限是 72 bytes（不是字元：一個中文字占 3 bytes）
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes long"
    return None


MAX_USERNAME_LENGTH = 30


def validate_username(username: str) -> Optional[str]:
    """驗證使用者名稱（規則與前端註冊頁相同），回傳錯誤訊息；符合規則時回傳 None"""
    if len(username) < 3:
        return "Username must be at least 3 characters long"
    if len(username) > MAX_USERNAME_LENGTH:
        return f"Username must be at most {MAX_USERNAME_LENGTH} characters long"
    if not re.fullmatch(r'[a-zA-Z0-9_]+', username):
        return "Username can only contain letters, numbers and underscores"
    return None


async def register(
    email: str,
    password: str, 
    username: str,
    info: strawberry.Info
) -> AuthPayload:
    """註冊新用戶"""
    # 從 context 獲取 db_session
    db_session = info.context.get("db_session")

    # email 不分大小寫：Alice@x.com 和 alice@x.com 是同一個信箱，統一存成小寫
    email = email.strip().lower()
    username = username.strip()

    # 驗證 email 格式
    if not validate_email(email):
        raise ValueError("Invalid email format")

    username_error = validate_username(username)
    if username_error:
        raise ValueError(username_error)
    
    # 驗證密碼強度
    password_error = validate_password(password)
    if password_error:
        raise ValueError(password_error)
    
    # 檢查 email 是否已存在（用 lower 比對，舊資料即使存了大寫也擋得住）
    result = await db_session.execute(
        select(User).where(func.lower(User.email) == email)
    )
    if result.scalar_one_or_none():
        raise ValueError("Email already registered")
    
    # 檢查 username 是否已存在
    result = await db_session.execute(
        select(User).where(User.username == username)
    )
    if result.scalar_one_or_none():
        raise ValueError("Username already taken")
    
    # 創建新用戶
    hashed_password = await AuthService.get_password_hash_async(password)
    new_user = User(
        email=email,
        username=username,
        hashed_password=hashed_password,
        is_active=True
    )
    
    db_session.add(new_user)
    try:
        await db_session.commit()  # id 與 created_at 等伺服器端預設值由 INSERT ... RETURNING 帶回，不必再 refresh
    except IntegrityError:
        # 兩個請求同時用同一個 email／username 註冊：都通過了上面的檢查，後寫入的被 unique 約束擋下
        await db_session.rollback()
        raise ValueError("Email or username already registered")

    # 這個請求接下來以新帳號的身分解析，回傳的 user 才看得到自己的 email
    info.context.set_current_user(new_user)

    # 生成 JWT token
    token = AuthService.create_access_token(
        data={"sub": str(new_user.id)}
    )
    
    return AuthPayload(
        user=UserType.from_orm(new_user),
        token=token
    )


async def login(
    email: str,
    password: str,
    info: strawberry.Info
) -> AuthPayload:
    """用戶登入"""
    # 從 context 獲取 db_session
    db_session = info.context.get("db_session")
    
    # 查找用戶（email 不分大小寫）
    result = await db_session.execute(
        select(User).where(func.lower(User.email) == email.strip().lower())
    )
    user = result.scalars().first()

    # 帳號不存在時也比對一次假的雜湊：兩種情況花的時間相同，無法從回應時間猜出帳號是否存在
    password_ok = await AuthService.verify_password_async(
        password, user.hashed_password if user else DUMMY_PASSWORD_HASH
    )
    if not user or not password_ok:
        raise ValueError("Invalid email or password")
    
    # 檢查用戶是否啟用
    if not user.is_active:
        raise ValueError("User account is disabled")
    
    # 這個請求接下來以登入者的身分解析，回傳的 user 才看得到自己的 email
    info.context.set_current_user(user)

    # 生成 JWT token
    token = AuthService.create_access_token(
        data={"sub": str(user.id)}
    )
    
    return AuthPayload(
        user=UserType.from_orm(user),
        token=token
    )