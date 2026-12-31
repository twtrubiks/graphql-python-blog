from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.comment import Comment
from app.models.post import Post
from app.graphql.utils import MAX_PAGE_SIZE


class CommentService:

    @staticmethod
    async def create_comment(
        db: AsyncSession,
        post_id: int,
        content: str,
        user_id: int
    ) -> Comment:
        """創建新評論"""
        # 檢查內容是否為空
        if not content or not content.strip():
            raise ValueError("評論內容不能為空")

        # 檢查文章是否存在（已軟刪除的文章視同不存在）
        # 未發布的文章只有作者本人可以評論；對其他人來說視同不存在，
        # 錯誤訊息也要相同，否則可以用「不能評論未發布的文章」來探測哪些 id 是草稿
        post = await db.get(Post, post_id)
        if post is None or not post.is_visible_to(user_id):
            raise ValueError("文章不存在")

        # 創建評論
        comment = Comment(
            content=content.strip(),
            post_id=post_id,
            user_id=user_id
        )

        db.add(comment)
        await db.commit()
        await db.refresh(comment, ["author", "post"])

        return comment

    @staticmethod
    async def get_post_comments(
        db: AsyncSession,
        post_id: int,
        limit: Optional[int] = None,
        offset: Optional[int] = None
    ) -> List[Comment]:
        """獲取文章的評論列表"""
        query = select(Comment).where(
            and_(
                Comment.post_id == post_id,
                Comment.deleted_at.is_(None)  # 排除已刪除的評論
            )
        ).options(
            selectinload(Comment.author)
        ).order_by(Comment.created_at, Comment.id)  # 按創建時間排序；同時間的以 id 決定，分頁才穩定

        # 負數會變成資料庫錯誤；limit 為 0 以前被當成「沒有指定」而回傳全部
        if limit is not None:
            query = query.limit(min(max(limit, 1), MAX_PAGE_SIZE))
        if offset is not None:
            query = query.offset(max(offset, 0))

        result = await db.execute(query)
        return result.scalars().all()

    @staticmethod
    async def get_comment_count(db: AsyncSession, post_id: int) -> int:
        """獲取文章的評論總數"""
        query = select(func.count()).select_from(Comment).where(
            and_(
                Comment.post_id == post_id,
                Comment.deleted_at.is_(None)
            )
        )
        result = await db.execute(query)
        return result.scalar_one()

    @staticmethod
    async def update_comment(
        db: AsyncSession,
        comment_id: int,
        content: str,
        user_id: int
    ) -> Comment:
        """編輯評論 - 只有評論作者可以編輯"""
        # 檢查內容是否為空
        if not content or not content.strip():
            raise ValueError("評論內容不能為空")

        # 獲取評論
        comment = await db.get(Comment, comment_id, options=[selectinload(Comment.author), selectinload(Comment.post)])
        if not comment:
            raise ValueError("評論不存在")

        # 檢查是否已刪除
        if comment.deleted_at:
            raise ValueError("評論已被刪除")

        # 檢查權限：只有評論作者可以編輯（與刪除不同，文章作者不能編輯他人評論）
        if comment.user_id != user_id:
            raise PermissionError("沒有權限編輯此評論")

        # 更新內容
        comment.content = content.strip()
        comment.updated_at = datetime.now(timezone.utc)

        await db.commit()
        # author 與 post 在讀取時已經 selectinload，session 設定 expire_on_commit=False，commit 後不必重新載入

        return comment

    @staticmethod
    async def delete_comment(
        db: AsyncSession,
        comment_id: int,
        user_id: int
    ) -> Comment:
        """刪除評論（軟刪除），回傳被刪除的評論供呼叫端發布事件"""
        # 獲取評論
        comment = await db.get(Comment, comment_id, options=[selectinload(Comment.post)])
        if not comment:
            raise ValueError("評論不存在")

        # 檢查是否已刪除
        if comment.deleted_at:
            raise ValueError("評論已被刪除")

        # 檢查權限：評論作者或文章作者可以刪除
        if comment.user_id != user_id and comment.post.author_id != user_id:
            raise PermissionError("沒有權限刪除此評論")

        # 軟刪除
        comment.deleted_at = datetime.now(timezone.utc)
        await db.commit()

        return comment
