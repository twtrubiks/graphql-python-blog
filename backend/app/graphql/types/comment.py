import strawberry
from typing import Optional
from datetime import datetime


@strawberry.type
class Comment:
    id: strawberry.ID
    content: str
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None

    # Relations - will be resolved by field resolvers
    author: Optional["UserType"] = None
    post: Optional["PostType"] = None

    @strawberry.field
    def createdAt(self) -> datetime:
        """回傳創建時間（camelCase 欄位）"""
        return self.created_at

    @strawberry.field
    def updatedAt(self) -> datetime:
        """回傳更新時間（camelCase 欄位）"""
        return self.updated_at

    @strawberry.field
    def deletedAt(self) -> Optional[datetime]:
        """回傳刪除時間（camelCase 欄位）"""
        return self.deleted_at

    @strawberry.field
    def is_deleted(self) -> bool:
        """檢查評論是否已被軟刪除"""
        return self.deleted_at is not None

    @classmethod
    def from_model(cls, comment, post=None) -> "Comment":
        """從 SQLAlchemy model 建立；author 必須已經載入，post 由呼叫端決定是否附上"""
        return cls(
            id=strawberry.ID(str(comment.id)),
            content=comment.content,
            created_at=comment.created_at,
            updated_at=comment.updated_at,
            deleted_at=comment.deleted_at,
            author=comment.author,
            post=post,
        )


@strawberry.input
class CommentInput:
    content: str


@strawberry.input
class UpdateCommentInput:
    """編輯評論的輸入類型"""
    content: str


@strawberry.type
class CommentMutationResponse:
    success: bool
    message: Optional[str] = None
    comment: Optional[Comment] = None


@strawberry.type
class DeleteCommentResponse:
    """
    刪除評論的回應。

    不回傳整則留言，而是回傳 deleted_id 與 post 兩個平行的欄位：
    前端的快取會依 deleted_id 把留言整筆移除，移除之後就讀不到掛在留言底下的資料了，
    所以文章（留言數）不能放在留言裡面。
    """
    success: bool
    message: Optional[str] = None
    # 被刪除的留言 id
    deleted_id: Optional[strawberry.ID] = None
    # 留言所屬的文章（帶著刪除後的 totalComments）；看不到這篇文章的人拿到 None
    post: Optional["PostType"] = None


# Forward declarations for circular imports
from app.graphql.types.user import UserType
from app.graphql.types.post import PostType