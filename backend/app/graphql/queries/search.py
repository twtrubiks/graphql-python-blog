import strawberry
from typing import List
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.post import Post, PostStatus
from app.models.user import User
from app.graphql.types.search import SearchResult
from app.graphql.types.post import PostType
from app.graphql.types.user import UserType
from app.graphql.utils import MAX_PAGE_SIZE

DEFAULT_SEARCH_LIMIT = 20


@strawberry.type
class SearchQuery:
    @strawberry.field
    async def search(
        self,
        term: str,
        info: strawberry.Info,
        limit: int = DEFAULT_SEARCH_LIMIT,
    ) -> List[SearchResult]:
        """
        搜尋文章和用戶

        limit 是文章與用戶「各自」最多回傳的筆數，上限為 MAX_PAGE_SIZE。
        """
        # 空白的搜尋詞會符合每一筆資料，等於把整個資料庫倒出來
        search_term = term.strip().lower()
        if not search_term:
            return []
        limit = min(max(limit, 1), MAX_PAGE_SIZE)

        db: AsyncSession = info.context["db_session"]
        results: List[SearchResult] = []

        def matches(column):
            # autoescape：使用者輸入的 % 和 _ 當成一般字元，而不是 LIKE 的萬用字元
            return func.lower(column).contains(search_term, autoescape=True)

        # 搜尋文章（只搜尋已發布且未被軟刪除的）
        post_stmt = (
            select(Post)
            .where(
                or_(matches(Post.title), matches(Post.content), matches(Post.excerpt)),
                Post.status == PostStatus.PUBLISHED,
                Post.deleted_at.is_(None),
            )
            .order_by(Post.published_at.desc(), Post.id.desc())
            .limit(limit)
        )
        posts = (await db.execute(post_stmt)).scalars().all()
        # author、tags 沒有預載入，交給 PostType 的 resolver 用 DataLoader 批次載入
        results.extend(PostType.from_columns(post) for post in posts)

        # 搜尋用戶（bio 是 NULL 時條件為 NULL，不會符合）
        user_stmt = (
            select(User)
            .where(or_(matches(User.username), matches(User.bio)))
            .order_by(User.username)
            .limit(limit)
        )
        users = (await db.execute(user_stmt)).scalars().all()
        results.extend(UserType.from_orm(user) for user in users)

        return results
