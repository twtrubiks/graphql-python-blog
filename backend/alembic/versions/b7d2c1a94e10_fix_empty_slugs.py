"""fix empty slugs

標題或標籤名稱全是符號／emoji 時，舊版程式產生的 slug 是空字串。
空 slug 的文章無法用網址開啟；前端以 slug 當快取的 key，只要列表裡有一篇，
整個文章列表就會顯示成「目前還沒有文章」。程式已經不會再產生空 slug，這裡修正既有資料。

Revision ID: b7d2c1a94e10
Revises: 84648632c780
Create Date: 2026-12-31 12:40:00

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b7d2c1a94e10'
down_revision: Union[str, Sequence[str], None] = '84648632c780'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 加上 id 保證唯一（slug 有 unique 約束）
    op.execute("UPDATE posts SET slug = 'post-' || id WHERE slug = ''")
    op.execute("UPDATE tags SET slug = 'tag-' || id WHERE slug = ''")


def downgrade() -> None:
    """Downgrade schema."""
    # 資料修正不需要還原：空 slug 本來就是錯誤的資料
