"""
用戶相關 Mutations

提供用戶個人資料更新功能。
"""

import re
import strawberry
from typing import Optional
from sqlalchemy import select
from strawberry.types import Info

from app.models.user import User
from app.graphql.types.user import UserType
from app.core.auth import require_auth

# 常數定義
MAX_BIO_LENGTH = 200
URL_PATTERN = re.compile(
    r'^https?://'  # http:// 或 https://
    r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,63}\.?|'  # 域名（TLD 最長 63 個字元，例如 .website、.photography）
    r'localhost|'  # localhost
    r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'  # IP
    r'(?::\d+)?'  # 可選的埠號
    r'(?:/?|[/?]\S+)$', re.IGNORECASE
)


@strawberry.input
class UpdateUserInput:
    """更新用戶資料的輸入類型"""
    username: Optional[str] = None
    full_name: Optional[str] = None
    bio: Optional[str] = None
    avatar_url: Optional[str] = None


async def update_me(
    info: Info,
    input: UpdateUserInput
) -> UserType:
    """
    更新當前認證用戶的個人資料

    Args:
        info: GraphQL context
        input: 要更新的欄位

    Returns:
        更新後的用戶資料

    Raises:
        ValueError: 如果 username 已被使用
    """
    db_session = info.context.get("db_session")
    current_user = await require_auth(info)

    # 獲取用戶
    result = await db_session.execute(
        select(User).where(User.id == current_user.id)
    )
    user = result.scalar_one()

    # 檢查 username 唯一性（先 strip 再比對，避免 " alice " 繞過檢查後撞上資料庫的 unique 限制）
    if input.username:
        new_username = input.username.strip()
        if not new_username:
            raise ValueError("Username cannot be empty")

        if new_username != user.username:
            existing = await db_session.execute(
                select(User).where(User.username == new_username)
            )
            if existing.scalar_one_or_none():
                raise ValueError("Username already taken")
            user.username = new_username

    # 更新欄位
    if input.full_name is not None:
        user.full_name = input.full_name.strip() if input.full_name else None

    if input.bio is not None:
        bio_value = input.bio.strip() if input.bio else None
        if bio_value and len(bio_value) > MAX_BIO_LENGTH:
            raise ValueError(f"個人簡介不能超過 {MAX_BIO_LENGTH} 字")
        user.bio = bio_value

    if input.avatar_url is not None:
        avatar_value = input.avatar_url.strip() if input.avatar_url else None
        if avatar_value and not URL_PATTERN.match(avatar_value):
            raise ValueError("請輸入有效的圖片網址")
        user.avatar_url = avatar_value

    await db_session.commit()
    await db_session.refresh(user)

    return UserType.from_orm(user)
