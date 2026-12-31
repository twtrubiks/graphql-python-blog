"""Tag service for managing tags"""

from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from slugify import slugify

from app.models.tag import Tag

MAX_TAG_NAME_LENGTH = 50  # tags.name 的欄位長度
# tags.slug 的欄位長度也是 50；留空間給重複時加上的 "-2"、"-3" 等後綴
MAX_TAG_SLUG_BASE_LENGTH = 40


class TagService:
    @staticmethod
    async def get_or_create_tags(
        session: AsyncSession,
        tag_names: List[str]
    ) -> List[Tag]:
        """
        根據標籤名稱列表取得或創建標籤

        Args:
            session: 資料庫 session
            tag_names: 標籤名稱列表

        Returns:
            Tag 物件列表
        """
        if not tag_names:
            return []

        # 以「名稱」（不分大小寫）辨識標籤，而不是 slug：
        # slugify 會丟掉符號，"C++"、"C#"、"C" 的 slug 都是 "c"，用 slug 比對會把它們併成同一個標籤
        tags_by_name: dict[str, Tag] = {}
        new_slugs: set[str] = set()
        for name in tag_names:
            name = name.strip()
            if not name:
                continue
            if len(name) > MAX_TAG_NAME_LENGTH:
                raise ValueError(f"Tag name cannot be longer than {MAX_TAG_NAME_LENGTH} characters")

            # "Python" 與 "python" 只算一個。必須在查詢前就去重：
            # session 設定 autoflush=False，剛 add 的新標籤還沒寫入，查詢找不到，會再建一個而違反 unique
            key = name.lower()
            if key in tags_by_name:
                continue

            # 嘗試查找現有標籤
            result = await session.execute(
                select(Tag).where(func.lower(Tag.name) == key)
            )
            tag = result.scalars().first()

            if not tag:
                # 創建新標籤
                slug = await TagService._unique_slug(session, name, new_slugs)
                new_slugs.add(slug)
                tag = Tag(name=name, slug=slug)
                session.add(tag)

            tags_by_name[key] = tag

        return list(tags_by_name.values())

    @staticmethod
    async def _unique_slug(session: AsyncSession, name: str, pending: set[str]) -> str:
        """
        產生沒有被用過的 slug；重複時加上 -2、-3...（"C++" → c，"C#" → c-2）

        pending 是這一批剛建立、還沒寫入資料庫的 slug。
        """
        # 全是符號或 emoji 的名稱 slugify 後是空字串，改用固定的 "tag"
        base = slugify(name, max_length=MAX_TAG_SLUG_BASE_LENGTH) or "tag"
        result = await session.execute(select(Tag.slug).where(Tag.slug.like(f"{base}%")))
        taken = set(result.scalars()) | pending

        slug, counter = base, 2
        while slug in taken:
            slug = f"{base}-{counter}"
            counter += 1
        return slug

    @staticmethod
    async def get_all_tags(session: AsyncSession) -> List[Tag]:
        """
        取得所有可用標籤

        Args:
            session: 資料庫 session

        Returns:
            所有標籤的列表，按名稱排序
        """
        result = await session.execute(
            select(Tag).order_by(Tag.name)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_tag_by_slug(session: AsyncSession, slug: str) -> Tag | None:
        """
        根據 slug 取得標籤

        Args:
            session: 資料庫 session
            slug: 標籤的 slug

        Returns:
            Tag 物件或 None
        """
        result = await session.execute(
            select(Tag).where(Tag.slug == slug)
        )
        return result.scalar_one_or_none()
