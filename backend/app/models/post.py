from typing import TYPE_CHECKING, List
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Enum
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship, Mapped
from app.models.base import Base
import enum

if TYPE_CHECKING:
    from app.models.tag import Tag


class PostStatus(str, enum.Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class Post(Base):
    __tablename__ = "posts"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False, index=True)
    content = Column(Text, nullable=False)
    excerpt = Column(Text, nullable=True)
    status = Column(
        Enum(PostStatus),
        default=PostStatus.DRAFT,
        nullable=False
    )
    # PostgreSQL 不會自動替外鍵建索引；「某作者的文章」是常用查詢
    author_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    published_at = Column(DateTime(timezone=True), nullable=True)

    # Soft delete
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    author = relationship("User", back_populates="posts")
    tags: Mapped[List["Tag"]] = relationship(
        "Tag",
        secondary="post_tags",
        back_populates="posts"
    )
    comments = relationship("Comment", back_populates="post", cascade="all, delete-orphan")
    likes = relationship("Like", back_populates="post", cascade="all, delete-orphan")

    def is_visible_to(self, user_id) -> bool:
        """
        這個使用者（None 代表未登入）看不看得到這篇文章：
        已發布的文章所有人可見，草稿／封存只有作者可見，已軟刪除的沒有人可見。
        """
        if self.deleted_at is not None:
            return False
        return self.status == PostStatus.PUBLISHED or (user_id is not None and self.author_id == user_id)

    def __repr__(self):
        return f"<Post(id={self.id}, title='{self.title[:30]}', status={self.status})>"