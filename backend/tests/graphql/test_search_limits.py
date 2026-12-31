"""search 的筆數上限與搜尋詞處理"""
import pytest

from app.graphql.utils import MAX_PAGE_SIZE
from app.models.post import Post, PostStatus
from tests.factories import UserFactory

SEARCH = """
query Search($term: String!, $limit: Int) {
    search(term: $term, limit: $limit) {
        __typename
        ... on PostType { title }
        ... on UserType { username fullName avatarUrl }
    }
}
"""


async def search(client, term: str, limit: int | None = None) -> list[dict]:
    variables = {"term": term} if limit is None else {"term": term, "limit": limit}
    data = (await client.post("/graphql", json={"query": SEARCH, "variables": variables})).json()
    assert "errors" not in data, data["errors"]
    return data["data"]["search"]


@pytest.fixture
async def many_posts(test_session, test_user):
    test_session.add_all([
        Post(title=f"Python 教學 {i:03d}", slug=f"python-{i}", content="內容",
             status=PostStatus.PUBLISHED, author_id=test_user.id)
        for i in range(MAX_PAGE_SIZE + 10)
    ])
    await test_session.commit()


@pytest.mark.parametrize("term", ["", "   "])
async def test_blank_term_returns_nothing(client, many_posts, term):
    """空白搜尋詞會符合每一筆資料，不能把整個資料庫倒出來"""
    assert await search(client, term) == []


async def test_default_limit(client, many_posts):
    assert len(await search(client, "python")) == 20


@pytest.mark.parametrize("limit, expected", [(5, 5), (1000, MAX_PAGE_SIZE), (0, 1), (-3, 1)])
async def test_limit_is_clamped(client, many_posts, limit, expected):
    assert len(await search(client, "python", limit)) == expected


@pytest.mark.parametrize("term", ["%", "_"])
async def test_like_wildcards_are_literal(client, many_posts, term):
    """% 和 _ 是 LIKE 的萬用字元，沒有跳脫的話搜尋 "%" 會符合全部資料"""
    assert await search(client, term) == []


async def test_search_term_with_percent_matches_literally(client, test_session, test_user):
    test_session.add_all([
        Post(title="折扣 100% 回饋", slug="a", content="x", status=PostStatus.PUBLISHED, author_id=test_user.id),
        Post(title="折扣 1000 元", slug="b", content="x", status=PostStatus.PUBLISHED, author_id=test_user.id),
    ])
    await test_session.commit()

    assert await search(client, "100%") == [{"__typename": "PostType", "title": "折扣 100% 回饋"}]


async def test_user_result_includes_profile_fields(client, test_session):
    """搜尋到的用戶要帶完整的個人資料（以前手動建立 UserType 時漏了 fullName、avatarUrl）"""
    user = await UserFactory.create(test_session, username="searchable")
    user.full_name = "Search Able"
    user.avatar_url = "https://example.com/a.png"
    await test_session.commit()

    assert await search(client, "searchable") == [{
        "__typename": "UserType", "username": "searchable",
        "fullName": "Search Able", "avatarUrl": "https://example.com/a.png",
    }]
