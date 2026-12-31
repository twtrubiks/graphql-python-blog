"""
JWT 與密碼雜湊的唯一實作

正式程式碼（AuthService、GraphQLContext）與測試都使用這裡的函式，
避免兩份實作悄悄分歧。設定在呼叫時才讀取 settings，測試可以直接調整。
"""
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional
import bcrypt
import jwt
from app.core.config import settings


# bcrypt 只使用密碼的前 72 bytes；bcrypt 5 起超過長度會直接拋出 ValueError
MAX_PASSWORD_BYTES = 72


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against a hashed password."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except ValueError:
        # 超過 72 bytes 的密碼不可能是正確密碼（註冊時就擋掉了），當成一般的密碼錯誤，
        # 不把 bcrypt 的錯誤訊息丟給客戶端
        return False

def get_password_hash(password: str) -> str:
    """Hash a password."""
    return bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(),
    ).decode("utf-8")

# bcrypt 刻意設計得很慢（一次約 0.2 秒）而且是同步運算，直接在 async 函式裡呼叫會卡住
# event loop，這段時間所有其他請求都動不了。以下兩個版本把運算丟到 thread 執行。
async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)


async def get_password_hash_async(password: str) -> str:
    return await asyncio.to_thread(get_password_hash, password)


# 帳號不存在時拿來比對的假雜湊，讓「帳號不存在」和「密碼錯誤」花一樣久的時間，
# 不能從回應時間猜出某個 email 有沒有註冊
DUMMY_PASSWORD_HASH = get_password_hash("dummy-password-for-timing")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt

def decode_access_token(token: str) -> Optional[dict]:
    """Decode a JWT access token; invalid or expired tokens return None."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        return payload
    except jwt.PyJWTError:
        return None
