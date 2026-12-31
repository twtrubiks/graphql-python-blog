from typing import Optional, List, Tuple
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload
from app.models.post import Post, PostStatus
from app.models.tag import Tag, post_tags
from app.models.follow import Follow
from app.services.tag import TagService
from slugify import slugify


MAX_TITLE_LENGTH = 255  # posts.title 的欄位長度
# posts.slug 的欄位長度是 255；留空間給重複時加上的 "-2"、"-3" 等後綴
MAX_SLUG_LENGTH = 200


def make_slug(text: str) -> str:
    """
    把標題或使用者指定的 slug 轉成可以放在網址裡的字串。

    - 中文會轉成拼音，一個字變成好幾個字母，所以要限制長度（否則幾十個中文字就超過欄位長度）
    - 全是符號或 emoji 時 slugify 的結果是空字串，文章會變成無法用 slug 查到，改用固定的 "post"
    """
    return slugify(text, max_length=MAX_SLUG_LENGTH) or "post"


def validate_title(title: str) -> str:
    """回傳去掉前後空白的標題；不合規則時拋出 ValueError"""
    title = title.strip() if title else ""
    if not title:
        raise ValueError("Title cannot be empty")
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"Title cannot be longer than {MAX_TITLE_LENGTH} characters")
    return title


async def commit_or_conflict(session: AsyncSession) -> None:
    """
    commit；撞到 unique 約束時回報可以理解的錯誤。

    「先查有沒有重複、沒有才寫入」擋不住兩個同時送出的請求：兩邊都查到沒有重複，
    後寫入的那個在 commit 時被資料庫的 unique 約束擋下（例如同標題產生相同的 slug）。
    """
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ValueError("Conflict with another request, please try again")


class PostService:
    @staticmethod
    async def _ensure_unique_slug(session: AsyncSession, base_slug: str) -> str:
        """Ensure slug is unique by querying all similar slugs at once"""
        # Query all slugs that match the pattern
        stmt = select(Post.slug).where(
            Post.slug.like(f"{base_slug}%")
        )
        result = await session.execute(stmt)
        existing_slugs = {row[0] for row in result}
        
        # If base slug doesn't exist, use it
        if base_slug not in existing_slugs:
            return base_slug
        
        # Find the next available number
        counter = 1
        while f"{base_slug}-{counter}" in existing_slugs:
            counter += 1
        
        return f"{base_slug}-{counter}"
    
    @staticmethod
    async def create_post(
        session: AsyncSession,
        title: str,
        content: str,
        author_id: int,
        excerpt: Optional[str] = None,
        slug: Optional[str] = None,
        status: PostStatus = PostStatus.DRAFT,
        tag_names: Optional[List[str]] = None
    ) -> Post:
        """Create a new post"""
        title = validate_title(title)

        # Generate slug if not provided
        base_slug = make_slug(slug) if slug and slug.strip() else make_slug(title)

        # Ensure slug is unique with optimized query
        slug = await PostService._ensure_unique_slug(session, base_slug)

        # Create the post
        post = Post(
            title=title,
            slug=slug,
            content=content,
            excerpt=excerpt,
            status=status,
            author_id=author_id
        )

        # Set published_at if status is published
        if status == PostStatus.PUBLISHED:
            post.published_at = datetime.now(timezone.utc)

        # Handle tags
        if tag_names:
            tags = await TagService.get_or_create_tags(session, tag_names)
            post.tags = tags

        session.add(post)
        await commit_or_conflict(session)

        # Reload with relationships to avoid lazy loading issues
        result = await session.execute(
            select(Post)
            .options(
                selectinload(Post.tags),
                joinedload(Post.author)
            )
            .where(Post.id == post.id)
        )
        return result.scalar_one()
    
    @staticmethod
    async def get_post_by_slug(
        session: AsyncSession,
        slug: str,
        current_user_id: Optional[int] = None
    ) -> Optional[Post]:
        """Get a post by slug with permission check

        - Published posts are visible to everyone
        - Draft/archived posts are only visible to their authors
        - Soft-deleted posts are not visible
        """
        stmt = select(Post).options(
            joinedload(Post.author),
            selectinload(Post.tags)
        ).where(
            Post.slug == slug,
            Post.deleted_at.is_(None)  # Exclude soft-deleted posts
        )
        result = await session.execute(stmt)
        post = result.scalar_one_or_none()

        if not post:
            return None

        # Check permissions
        if post.status == PostStatus.PUBLISHED:
            return post

        # Draft or archived posts - only visible to author
        if current_user_id and post.author_id == current_user_id:
            return post

        return None
    
    @staticmethod
    async def get_posts(
        session: AsyncSession,
        page: int,
        limit: int,
        status_filter: Optional[PostStatus] = PostStatus.PUBLISHED,
        include_author: bool = True,
        search: Optional[str] = None
    ) -> Tuple[List[Post], int]:
        """Get paginated list of posts

        Args:
            session: Database session
            page: Page number (1-indexed)
            limit: Number of posts per page
            status_filter: Filter by post status
            include_author: Include author relation
            search: Search term to filter posts by title or content

        Returns:
            Tuple of (posts, total_count)
        """
        # Build base query - exclude soft-deleted posts
        query = select(Post).where(Post.deleted_at.is_(None))
        count_query = select(func.count()).select_from(Post).where(Post.deleted_at.is_(None))

        # Apply status filter
        if status_filter is not None:
            query = query.where(Post.status == status_filter)
            count_query = count_query.where(Post.status == status_filter)

        # Apply search filter
        if search and search.strip():
            # autoescape：使用者輸入的 % 和 _ 當成一般字元，而不是 LIKE 的萬用字元
            search_term = search.strip()
            search_condition = (
                Post.title.icontains(search_term, autoescape=True)
                | Post.content.icontains(search_term, autoescape=True)
            )
            query = query.where(search_condition)
            count_query = count_query.where(search_condition)

        # Include author and tags relations to avoid N+1 queries
        if include_author:
            query = query.options(joinedload(Post.author))

        # Always include tags
        query = query.options(selectinload(Post.tags))

        # Order by created_at descending (newest first)
        query = query.order_by(desc(Post.created_at), desc(Post.id))

        # Get total count
        total_count_result = await session.execute(count_query)
        total_count = total_count_result.scalar() or 0

        # Apply pagination
        offset = (page - 1) * limit
        query = query.offset(offset).limit(limit)

        # Execute query
        result = await session.execute(query)
        posts = result.scalars().unique().all()

        return posts, total_count
    
    @staticmethod
    async def get_post_with_permission_check(
        session: AsyncSession,
        post_id: int,
        current_user_id: Optional[int] = None
    ) -> Optional[Post]:
        """Get a post with permission check
        
        - Published posts are visible to everyone
        - Draft/archived posts are only visible to their authors
        - Soft-deleted posts are not visible
        """
        stmt = select(Post).options(
            joinedload(Post.author),
            selectinload(Post.tags)
        ).where(
            Post.id == post_id,
            Post.deleted_at.is_(None)  # Exclude soft-deleted posts
        )
        result = await session.execute(stmt)
        post = result.scalar_one_or_none()
        
        if not post:
            return None
        
        # Check permissions
        if post.status == PostStatus.PUBLISHED:
            return post
        
        # Draft or archived posts - only visible to author
        if current_user_id and post.author_id == current_user_id:
            return post
        
        return None
    
    @staticmethod
    def _build_posts_by_tag_query(tag_id: int):
        """Helper method to build query for posts by tag"""
        return (
            select(Post)
            .join(post_tags, Post.id == post_tags.c.post_id)
            .where(
                and_(
                    post_tags.c.tag_id == tag_id,
                    Post.deleted_at.is_(None),
                    Post.status == PostStatus.PUBLISHED
                )
            )
            .options(
                joinedload(Post.author),
                selectinload(Post.tags)
            )
            .order_by(desc(Post.created_at), desc(Post.id))
        )
    
    @staticmethod
    async def _count_posts_by_tag(session: AsyncSession, tag_id: int) -> int:
        """Helper method to count posts by tag"""
        query = (
            select(func.count())
            .select_from(Post)
            .join(post_tags, Post.id == post_tags.c.post_id)
            .where(
                and_(
                    post_tags.c.tag_id == tag_id,
                    Post.deleted_at.is_(None),
                    Post.status == PostStatus.PUBLISHED
                )
            )
        )
        result = await session.execute(query)
        return result.scalar() or 0
    
    @staticmethod
    async def get_posts_by_tag(
        session: AsyncSession,
        tag_slug: str,
        page: int,
        limit: int
    ) -> Tuple[List[Post], int]:
        """Get posts filtered by tag slug"""
        # Get the tag
        tag = await TagService.get_tag_by_slug(session, tag_slug)
        if not tag:
            return [], 0
        
        # Build and execute query
        query = PostService._build_posts_by_tag_query(tag.id)
        
        # Get total count
        total_count = await PostService._count_posts_by_tag(session, tag.id)
        
        # Apply pagination
        offset = (page - 1) * limit
        query = query.offset(offset).limit(limit)
        
        # Execute and return results
        result = await session.execute(query)
        posts = result.scalars().unique().all()
        
        return posts, total_count
    
    @staticmethod
    async def _get_tag_ids_by_slugs(session: AsyncSession, slugs: List[str]) -> List[int]:
        """Helper method to get tag IDs by slugs"""
        result = await session.execute(
            select(Tag.id).where(Tag.slug.in_(slugs))
        )
        return [row[0] for row in result]
    
    @staticmethod
    def _build_posts_with_all_tags_query(tag_ids: List[int]):
        """Build query for posts that have ALL specified tags"""
        # First get post IDs that have all tags
        post_ids_subquery = (
            select(Post.id)
            .join(post_tags, Post.id == post_tags.c.post_id)
            .where(
                and_(
                    post_tags.c.tag_id.in_(tag_ids),
                    Post.deleted_at.is_(None),
                    Post.status == PostStatus.PUBLISHED
                )
            )
            .group_by(Post.id)
            .having(func.count(post_tags.c.tag_id) == len(tag_ids))
            .subquery()
        )
        
        # Then get full posts
        return (
            select(Post)
            .where(Post.id.in_(select(post_ids_subquery.c.id)))
            .options(
                joinedload(Post.author),
                selectinload(Post.tags)
            )
            .order_by(desc(Post.created_at), desc(Post.id))
        )
    
    @staticmethod
    def _build_posts_with_any_tags_query(tag_ids: List[int]):
        """Build query for posts that have ANY of the specified tags"""
        return (
            select(Post)
            .join(post_tags, Post.id == post_tags.c.post_id)
            .where(
                and_(
                    post_tags.c.tag_id.in_(tag_ids),
                    Post.deleted_at.is_(None),
                    Post.status == PostStatus.PUBLISHED
                )
            )
            .distinct()
            .options(
                joinedload(Post.author),
                selectinload(Post.tags)
            )
            .order_by(desc(Post.created_at), desc(Post.id))
        )
    
    @staticmethod
    async def _count_posts_with_all_tags(session: AsyncSession, tag_ids: List[int]) -> int:
        """Count posts that have ALL specified tags"""
        count_subquery = (
            select(Post.id)
            .join(post_tags, Post.id == post_tags.c.post_id)
            .where(
                and_(
                    post_tags.c.tag_id.in_(tag_ids),
                    Post.deleted_at.is_(None),
                    Post.status == PostStatus.PUBLISHED
                )
            )
            .group_by(Post.id)
            .having(func.count(post_tags.c.tag_id) == len(tag_ids))
            .subquery()
        )
        
        result = await session.execute(
            select(func.count()).select_from(count_subquery)
        )
        return result.scalar() or 0
    
    @staticmethod
    async def _count_posts_with_any_tags(session: AsyncSession, tag_ids: List[int]) -> int:
        """Count posts that have ANY of the specified tags"""
        query = (
            select(func.count(Post.id.distinct()))
            .select_from(Post)
            .join(post_tags, Post.id == post_tags.c.post_id)
            .where(
                and_(
                    post_tags.c.tag_id.in_(tag_ids),
                    Post.deleted_at.is_(None),
                    Post.status == PostStatus.PUBLISHED
                )
            )
        )
        
        result = await session.execute(query)
        return result.scalar() or 0
    
    @staticmethod
    async def get_posts_by_tags(
        session: AsyncSession,
        tag_slugs: List[str],
        require_all: bool,
        page: int,
        limit: int
    ) -> Tuple[List[Post], int]:
        """Get posts filtered by multiple tags

        Args:
            tag_slugs: List of tag slugs to filter by
            require_all: If True, posts must have ALL tags. If False, posts with ANY tag match
        """
        # Get tag IDs
        tag_ids = await PostService._get_tag_ids_by_slugs(session, tag_slugs)
        if not tag_ids:
            return [], 0
        # 不存在的 slug 查不到 ID，會從條件中消失；要求全部標籤時，這種情況不可能有文章符合
        if require_all and len(tag_ids) < len(set(tag_slugs)):
            return [], 0

        # Build query based on require_all flag
        if require_all:
            query = PostService._build_posts_with_all_tags_query(tag_ids)
            total_count = await PostService._count_posts_with_all_tags(session, tag_ids)
        else:
            query = PostService._build_posts_with_any_tags_query(tag_ids)
            total_count = await PostService._count_posts_with_any_tags(session, tag_ids)

        # Apply pagination
        offset = (page - 1) * limit
        query = query.offset(offset).limit(limit)

        # Execute and return results
        result = await session.execute(query)
        posts = result.scalars().unique().all()

        return posts, total_count

    # ========== Update Post Methods ==========

    @staticmethod
    async def get_post_for_author(
        session: AsyncSession, post_id: int, author_id: int, action: str, *options
    ) -> Post:
        """取得未刪除的文章並確認是作者本人；action 是錯誤訊息裡的動作（edit、delete…），options 是額外的載入選項"""
        result = await session.execute(
            select(Post)
            .options(*options)
            .where(Post.id == post_id, Post.deleted_at.is_(None))
        )
        post = result.scalar_one_or_none()
        if not post:
            raise ValueError("Post not found")
        if post.author_id != author_id:
            raise ValueError(f"You don't have permission to {action} this post")
        return post

    @staticmethod
    def _apply_field_updates(
        post: Post,
        title: Optional[str],
        content: Optional[str],
        excerpt: Optional[str],
        status: Optional[str]
    ) -> None:
        """套用欄位更新"""
        if title is not None:
            post.title = validate_title(title)

        if content is not None:
            if not content.strip():
                raise ValueError("Content cannot be empty")
            post.content = content

        if excerpt is not None:
            post.excerpt = excerpt

        if status is not None:
            post.status = status
            if status == PostStatus.PUBLISHED.value and not post.published_at:
                post.published_at = datetime.now(timezone.utc)
            elif status != PostStatus.PUBLISHED.value:
                # 與 unpublishPost 一致：取消發布時清除發布時間，重新發布時才會設定新的時間
                post.published_at = None

    @staticmethod
    async def _apply_slug_update(
        session: AsyncSession, post: Post, slug: Optional[str]
    ) -> None:
        """套用 slug 更新（含唯一性檢查）"""
        if slug is None:
            return
        # 和建立文章時一樣正規化：slug 會放在網址裡，不能有空白、斜線、問號等字元
        if not slugify(slug):
            raise ValueError("Slug must contain letters or numbers")
        slug = make_slug(slug)
        existing = await session.execute(
            select(Post).where(Post.slug == slug, Post.id != post.id)
        )
        if existing.scalar_one_or_none():
            raise ValueError("Slug already exists")
        post.slug = slug

    @staticmethod
    async def _reload_post_with_relations(session: AsyncSession, post_id: int) -> Post:
        """重新載入 post 及其關聯"""
        result = await session.execute(
            select(Post)
            .options(selectinload(Post.tags), joinedload(Post.author))
            .where(Post.id == post_id)
        )
        return result.scalar_one()

    @staticmethod
    async def update_post(
        session: AsyncSession,
        post_id: int,
        author_id: int,
        title: Optional[str] = None,
        content: Optional[str] = None,
        excerpt: Optional[str] = None,
        status: Optional[str] = None,
        slug: Optional[str] = None,
        tag_names: Optional[List[str]] = None
    ) -> Post:
        """更新文章"""
        # 替換標籤前要先載入原本的標籤，async 環境不能延遲載入
        post = await PostService.get_post_for_author(session, post_id, author_id, "edit", selectinload(Post.tags))
        PostService._apply_field_updates(post, title, content, excerpt, status)
        await PostService._apply_slug_update(session, post, slug)

        # Handle tags update (if provided, replace all tags)
        if tag_names is not None:
            tags = await TagService.get_or_create_tags(session, tag_names)
            post.tags = tags

        post.updated_at = datetime.now(timezone.utc)
        await commit_or_conflict(session)
        return await PostService._reload_post_with_relations(session, post.id)

    @staticmethod
    async def get_posts_by_followed_users(
        session: AsyncSession,
        user_id: int,
        page: int,
        limit: int
    ) -> Tuple[List[Post], int]:
        """
        獲取用戶追蹤的所有人的已發布文章（分頁）

        Args:
            session: 資料庫 session
            user_id: 當前用戶 ID（追蹤者）
            page: 頁碼（從 1 開始）
            limit: 每頁數量

        Returns:
            Tuple[List[Post], int]: (文章列表, 總數)
        """
        # 獲取用戶追蹤的所有人的 ID
        following_ids_subquery = (
            select(Follow.followed_id)
            .where(Follow.follower_id == user_id)
            .subquery()
        )

        # 建立基本查詢條件
        base_condition = and_(
            Post.author_id.in_(select(following_ids_subquery)),
            Post.status == PostStatus.PUBLISHED,
            Post.deleted_at.is_(None)
        )

        # 計算總數
        count_query = select(func.count()).select_from(Post).where(base_condition)
        count_result = await session.execute(count_query)
        total_count = count_result.scalar() or 0

        # 如果沒有追蹤任何人，直接返回空列表
        if total_count == 0:
            return [], 0

        # 查詢文章
        query = (
            select(Post)
            .where(base_condition)
            .options(
                joinedload(Post.author),
                selectinload(Post.tags)
            )
            .order_by(desc(Post.created_at), desc(Post.id))
            .offset((page - 1) * limit)
            .limit(limit)
        )

        result = await session.execute(query)
        posts = result.scalars().unique().all()

        return list(posts), total_count

    @staticmethod
    async def get_posts_by_author(
        session: AsyncSession,
        author_id: int,
        status: Optional[str],
        page: int,
        limit: int
    ) -> Tuple[List[Post], int]:
        """
        獲取指定作者的文章（包含草稿和已發布）

        Args:
            session: 資料庫 session
            author_id: 作者 ID
            status: 文章狀態篩選 ('published', 'draft', 或 None 表示全部)
            page: 頁碼（從 1 開始）
            limit: 每頁數量

        Returns:
            Tuple[List[Post], int]: (文章列表, 總數)
        """
        # 建立基本條件：作者 ID + 未刪除
        base_condition = and_(
            Post.author_id == author_id,
            Post.deleted_at.is_(None)
        )

        # 如果有指定狀態，加入篩選條件
        if status:
            base_condition = and_(base_condition, Post.status == status)

        # 計算總數
        count_query = select(func.count()).select_from(Post).where(base_condition)
        count_result = await session.execute(count_query)
        total_count = count_result.scalar() or 0

        # 查詢文章
        query = (
            select(Post)
            .where(base_condition)
            .options(
                joinedload(Post.author),
                selectinload(Post.tags)
            )
            .order_by(desc(Post.created_at), desc(Post.id))
            .offset((page - 1) * limit)
            .limit(limit)
        )

        result = await session.execute(query)
        posts = result.scalars().unique().all()

        return list(posts), total_count