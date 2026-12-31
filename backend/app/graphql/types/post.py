from __future__ import annotations
import strawberry
from typing import Optional, List, Annotated
from datetime import datetime
from enum import Enum
from sqlalchemy import select

from app.graphql.types.tag import TagType
from app.models.tag import Tag, post_tags


@strawberry.enum
class PostStatus(Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


@strawberry.type
class PostType:
    # 與其他型別一致用 ID：前端的正規化快取以「型別:id」當 key，
    # 訂閱事件（postDeleted 回傳 ID）與 mutation 的變數（ID）才能對到同一筆資料
    id: strawberry.ID
    title: str
    slug: str
    content: str
    status: PostStatus
    created_at: datetime
    updated_at: datetime
    published_at: Optional[datetime]
    author_id: int
    _author: strawberry.Private[Optional[object]] = None
    _excerpt: strawberry.Private[Optional[str]] = None
    _tags: strawberry.Private[Optional[List[object]]] = None
    _comments: strawberry.Private[Optional[List[object]]] = None
    
    @strawberry.field
    def excerpt(self) -> str:
        """Generate excerpt from content or use provided excerpt"""
        # Get the actual excerpt from the database model if it exists
        if self._excerpt:
            return self._excerpt
        # Otherwise, generate from content（content 不可為 NULL，空字串時摘要也是空字串）
        max_length = 150
        if len(self.content) > max_length:
            return self.content[:max_length] + "..."
        return self.content
    
    @strawberry.field
    async def author(self, info: strawberry.Info) -> Annotated["UserType", strawberry.lazy("app.graphql.types.user")]:
        """Resolve author relationship"""
        from app.graphql.types.user import UserType
        from app.services.user import UserService
        
        # If author was preloaded, use it
        if self._author:
            return UserType.from_orm(self._author)
        
        # Check if DataLoader is available
        dataloaders = info.context.get("dataloaders")
        if dataloaders:
            # Use DataLoader for batching
            user = await dataloaders.get_user_loader().load(self.author_id)
            return UserType.from_orm(user) if user else None
        
        # Fallback to direct database query
        session = info.context["db_session"]
        user = await UserService.get_user_by_id(session, self.author_id)
        return UserType.from_orm(user) if user else None

    @strawberry.field
    def createdAt(self) -> datetime:
        return self.created_at

    @strawberry.field
    def updatedAt(self) -> datetime:
        return self.updated_at

    @strawberry.field
    def publishedAt(self) -> Optional[datetime]:
        return self.published_at
    
    @strawberry.field
    async def tags(self, info: strawberry.Info) -> List[TagType]:
        """Resolve tags relationship"""
        # If tags were preloaded, use them
        if self._tags is not None:
            return [TagType.from_model(tag) for tag in self._tags]

        # Check if DataLoader is available
        dataloaders = info.context.get("dataloaders")
        if dataloaders:
            # Use DataLoader for batching
            tags = await dataloaders.get_post_tags_loader().load(int(self.id))
            return [TagType.from_model(tag) for tag in tags]

        # Fallback to direct database query
        session = info.context["db_session"]
        result = await session.execute(
            select(Tag)
            .join(post_tags, Tag.id == post_tags.c.tag_id)
            .where(post_tags.c.post_id == int(self.id))
        )
        return [TagType.from_model(tag) for tag in result.scalars()]
    
    @strawberry.field
    async def comments(
        self, 
        info: strawberry.Info,
        limit: Optional[int] = None,
        offset: Optional[int] = None
    ) -> List[Annotated["Comment", strawberry.lazy("app.graphql.types.comment")]]:
        """Resolve comments relationship with pagination"""
        from app.graphql.types.comment import Comment
        from app.services.comment import CommentService
        
        # Check if DataLoader is available and no pagination is requested
        dataloaders = info.context.get("dataloaders")
        if dataloaders and limit is None and offset is None:
            # Use DataLoader for batching when no pagination
            comments = await dataloaders.get_post_comments_loader().load(int(self.id))
        else:
            # Fallback to direct query for paginated results
            session = info.context["db_session"]
            comments = await CommentService.get_post_comments(
                db=session,
                post_id=int(self.id),
                limit=limit,
                offset=offset
            )
        
        # Convert to GraphQL types（不附上 post，避免循環參照）
        return [Comment.from_model(comment) for comment in comments]
    
    @strawberry.field
    async def total_comments(self, info: strawberry.Info) -> int:
        """Get total comment count for this post"""
        from app.services.comment import CommentService

        # Check if DataLoader is available
        dataloaders = info.context.get("dataloaders")
        if dataloaders:
            # Use DataLoader for batching
            return await dataloaders.get_comment_count_loader().load(int(self.id))

        # Fallback to direct database query
        session = info.context["db_session"]
        return await CommentService.get_comment_count(session, int(self.id))
    
    @strawberry.field
    async def likes_count(self, info: strawberry.Info) -> int:
        """Get total likes count for this post"""
        from app.services.like import LikeService
        
        # Check if DataLoader is available
        dataloaders = info.context.get("dataloaders")
        if dataloaders:
            # Use DataLoader for batching
            return await dataloaders.get_like_count_loader().load(int(self.id))
        
        # Fallback to direct database query
        session = info.context["db_session"]
        return await LikeService.get_post_likes_count(session, int(self.id))
    
    @strawberry.field
    async def is_liked(self, info: strawberry.Info) -> bool:
        """Check if current user has liked this post"""
        from app.services.like import LikeService
        from app.core.deps import get_current_user_id
        
        # Check if DataLoader is available
        dataloaders = info.context.get("dataloaders")
        if dataloaders:
            # Use DataLoader for batching
            return await dataloaders.get_user_liked_posts_loader().load(int(self.id))
        
        # Fallback to direct database query
        session = info.context["db_session"]
        user_id = await get_current_user_id(info)
        return await LikeService.is_post_liked_by_user(session, int(self.id), user_id)
    
    @classmethod
    def from_columns(cls, post):
        """
        只用文章自己的欄位建立 PostType，不碰 author、tags 等關聯。

        關聯沒有預載入時使用：async 環境下讀取未載入的關聯會觸發延遲載入而出錯，
        改由 author、tags 的 resolver 透過 DataLoader 載入。
        """
        return cls(
            id=strawberry.ID(str(post.id)),
            title=post.title,
            slug=post.slug,
            content=post.content,
            _excerpt=post.excerpt,
            status=PostStatus(post.status),
            author_id=post.author_id,
            created_at=post.created_at,
            updated_at=post.updated_at,
            published_at=post.published_at
        )

    @classmethod
    def from_orm(cls, post):
        """Create PostType from ORM model（author 與 tags 必須已經預載入）"""
        return cls(
            id=strawberry.ID(str(post.id)),
            title=post.title,
            slug=post.slug,
            content=post.content,
            _excerpt=post.excerpt,  # Store the actual excerpt
            _author=getattr(post, 'author', None),  # Store preloaded author if exists
            _tags=getattr(post, 'tags', None),  # Store preloaded tags if exists
            status=PostStatus(post.status),  # model 的 PostStatus 是 str enum，可以直接用值轉換
            author_id=post.author_id,
            created_at=post.created_at,
            updated_at=post.updated_at,
            published_at=post.published_at
        )


@strawberry.type
class PageInfo:
    """Pagination information"""
    has_next_page: bool
    has_previous_page: bool
    total_count: int
    current_page: int
    total_pages: int
    # 這一頁第一筆與最後一筆的 cursor（Relay connection 的慣例；沒有資料時為 None）。
    # 分頁用的是 page／limit，這兩個欄位是給前端的 Houdini 用的，見 PostEdge.cursor
    start_cursor: Optional[str] = None
    end_cursor: Optional[str] = None


@strawberry.type
class PostEdge:
    """Edge for post in connection"""
    node: PostType

    @strawberry.field
    def cursor(self) -> str:
        """
        這筆資料在清單裡的識別字串（Relay connection 的慣例）。

        分頁用的是 page／limit，不是 cursor；提供這個欄位是因為前端的 Houdini
        對 edges { node } 形狀的清單會固定查詢 edges.cursor。
        """
        return str(self.node.id)


@strawberry.type
class PostConnection:
    """Paginated post connection"""
    edges: List[PostEdge]
    page_info: PageInfo


@strawberry.input
class PostInput:
    title: str
    content: str
    excerpt: Optional[str] = None
    slug: Optional[str] = None
    status: Optional[PostStatus] = PostStatus.DRAFT
    tags: Optional[List[str]] = None


@strawberry.input
class UpdatePostInput:
    title: Optional[str] = None
    content: Optional[str] = None
    excerpt: Optional[str] = None
    slug: Optional[str] = None
    status: Optional[PostStatus] = None
    tags: Optional[List[str]] = None
