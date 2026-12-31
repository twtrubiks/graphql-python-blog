"""輸入驗證與可見性：這些情況以前會變成資料庫錯誤（伺服器發生錯誤）或洩漏不該看到的資料"""
import pytest
from sqlalchemy import select

from app.models.comment import Comment
from app.models.like import Like
from app.models.post import Post, PostStatus
from app.models.tag import Tag
from app.models.user import User
from app.core.security import create_access_token

CREATE_POST = """
mutation Create($input: PostInput!) {
    createPost(input: $input) { id title slug tags { name slug } }
}
"""
UPDATE_POST = """
mutation Update($id: ID!, $input: UpdatePostInput!) {
    updatePost(id: $id, input: $input) { slug title }
}
"""


async def gql(client, query: str, **variables) -> dict:
    return (await client.post("/graphql", json={"query": query, "variables": variables})).json()


async def create_post(client, **input_fields) -> dict:
    return await gql(client, CREATE_POST, input={"content": "內容", **input_fields})


def as_user(client, user) -> None:
    client.headers["Authorization"] = f"Bearer {create_access_token(data={'sub': str(user.id)})}"


class TestPostSlug:
    @pytest.mark.parametrize("title", ["？？？", "🔥🔥", "!!!"])
    async def test_title_without_letters_gets_fallback_slug(self, authenticated_client, title):
        """標題全是符號或 emoji 時 slugify 的結果是空字串，文章會無法用 slug 查到"""
        data = await create_post(authenticated_client, title=title, status="PUBLISHED")

        slug = data["data"]["createPost"]["slug"]
        assert slug == "post"
        found = await gql(authenticated_client, "query($slug: String!) { post(slug: $slug) { title } }", slug=slug)
        assert found["data"]["post"]["title"] == title

    async def test_fallback_slug_stays_unique(self, authenticated_client):
        slugs = [(await create_post(authenticated_client, title="？？？"))["data"]["createPost"]["slug"] for _ in range(3)]

        assert slugs == ["post", "post-1", "post-2"]

    async def test_long_chinese_title_fits_slug_column(self, authenticated_client):
        """中文轉拼音後一個字變好幾個字母，255 個中文字的 slug 會遠超過欄位長度"""
        data = await create_post(authenticated_client, title="測試" * 127)

        assert "errors" not in data
        assert len(data["data"]["createPost"]["slug"]) <= 200

    async def test_title_longer_than_column(self, authenticated_client):
        data = await create_post(authenticated_client, title="a" * 256)

        assert data["errors"][0]["message"] == "Title cannot be longer than 255 characters"

    async def test_update_title_longer_than_column(self, authenticated_client, test_post):
        data = await gql(authenticated_client, UPDATE_POST, id=str(test_post.id), input={"title": "a" * 256})

        assert data["errors"][0]["message"] == "Title cannot be longer than 255 characters"

    async def test_update_slug_is_normalized(self, authenticated_client, test_post):
        """slug 會放在網址裡，不能原封不動存進空白、斜線、問號"""
        data = await gql(authenticated_client, UPDATE_POST, id=str(test_post.id), input={"slug": "My New/Slug?x"})

        assert data["data"]["updatePost"]["slug"] == "my-new-slug-x"

    @pytest.mark.parametrize("slug", ["", "   ", "？？？"])
    async def test_update_slug_without_letters_is_rejected(self, authenticated_client, test_post, slug):
        data = await gql(authenticated_client, UPDATE_POST, id=str(test_post.id), input={"slug": slug})

        assert data["errors"][0]["message"] == "Slug must contain letters or numbers"


class TestTags:
    async def test_names_with_same_slug_stay_separate(self, authenticated_client):
        """C++、C#、C 的 slug 都是 c；以 slug 比對會把三個標籤併成一個"""
        data = await create_post(authenticated_client, title="語言", tags=["C++", "C#", "C"])

        assert data["data"]["createPost"]["tags"] == [
            {"name": "C++", "slug": "c"},
            {"name": "C#", "slug": "c-2"},
            {"name": "C", "slug": "c-3"},
        ]

    async def test_existing_tag_is_reused_case_insensitively(self, authenticated_client, test_session):
        await create_post(authenticated_client, title="第一篇", tags=["Python"])
        data = await create_post(authenticated_client, title="第二篇", tags=["python", "PYTHON"])

        assert data["data"]["createPost"]["tags"] == [{"name": "Python", "slug": "python"}]
        assert len((await test_session.execute(select(Tag))).scalars().all()) == 1

    async def test_symbol_only_names_get_fallback_slug(self, authenticated_client):
        data = await create_post(authenticated_client, title="符號", tags=["！！", "🔥"])

        assert data["data"]["createPost"]["tags"] == [
            {"name": "！！", "slug": "tag"},
            {"name": "🔥", "slug": "tag-2"},
        ]

    async def test_name_longer_than_column(self, authenticated_client):
        data = await create_post(authenticated_client, title="太長", tags=["x" * 51])

        assert data["errors"][0]["message"] == "Tag name cannot be longer than 50 characters"

    async def test_long_chinese_name_fits_slug_column(self, authenticated_client):
        data = await create_post(authenticated_client, title="長標籤", tags=["資料庫" * 16])

        assert "errors" not in data
        assert len(data["data"]["createPost"]["tags"][0]["slug"]) <= 50


@pytest.fixture
async def others_draft(test_session, user_factory):
    """別人的草稿"""
    author = await user_factory.create(username="draft_author")
    post = Post(title="祕密草稿", slug="secret-draft", content="還沒公開的內容",
                status=PostStatus.DRAFT, author_id=author.id)
    test_session.add(post)
    await test_session.commit()
    return post


class TestOthersDraftIsInvisible:
    async def test_cannot_like_others_draft(self, authenticated_client, test_session, others_draft):
        data = await gql(authenticated_client,
                         "mutation($id: ID!) { likePost(postId: $id) { success message } }", id=str(others_draft.id))

        assert data["errors"][0]["message"] == "文章不存在"
        assert (await test_session.execute(select(Like))).scalars().all() == []

    async def test_author_can_like_own_draft(self, client, test_session, others_draft):
        as_user(client, await test_session.get(User, others_draft.author_id))

        data = await gql(client, "mutation($id: ID!) { likePost(postId: $id) { success } }", id=str(others_draft.id))

        assert data["data"]["likePost"]["success"] is True

    UNLIKE_WITH_CONTENT = "mutation($id: ID!) { unlikePost(postId: $id) { success message post { title content } } }"

    async def test_unlike_does_not_reveal_others_draft(self, authenticated_client, others_draft):
        """沒按過讚的人拿草稿 id 呼叫 unlikePost：不能拿到文章，也不能從訊息得知有這篇草稿"""
        data = await gql(authenticated_client, self.UNLIKE_WITH_CONTENT, id=str(others_draft.id))

        assert data["errors"][0]["message"] == "文章不存在"
        assert "還沒公開的內容" not in str(data)

    async def test_unlike_after_unpublish_removes_like_without_post(
        self, authenticated_client, test_session, test_user, others_draft
    ):
        """文章公開時按過讚、之後被改回草稿：仍然可以收回自己的讚，但回應不附文章"""
        test_session.add(Like(user_id=test_user.id, post_id=others_draft.id))
        await test_session.commit()

        data = await gql(authenticated_client, self.UNLIKE_WITH_CONTENT, id=str(others_draft.id))

        assert data["data"]["unlikePost"] == {"success": True, "message": "取消按讚成功", "post": None}
        assert (await test_session.execute(select(Like))).scalars().all() == []


class TestCommentPostField:
    """留言的 post 欄位不能成為讀取草稿的後門"""

    QUERY_FIELDS = "id post { title content excerpt totalComments author { username } tags { name } }"

    async def test_add_comment_returns_post_fields(self, authenticated_client, test_post):
        """以前回傳的是 ORM 物件，查 excerpt、author、tags 會出現 AttributeError"""
        data = await gql(authenticated_client,
                         "mutation($id: ID!) { addComment(postId: $id, content: \"留言\") { %s } }" % self.QUERY_FIELDS,
                         id=str(test_post.id))

        assert "errors" not in data
        assert data["data"]["addComment"]["post"] == {
            "title": "Test Post", "content": "This is a test post content.", "excerpt": "Test excerpt",
            "totalComments": 1, "author": {"username": "testuser"}, "tags": [],
        }

    async def test_update_comment_does_not_leak_unpublished_post(
        self, client, test_session, test_post, user_factory
    ):
        """B 在 A 的文章留言後，A 取消發布並改寫內容；B 編輯自己的留言時不能讀到草稿"""
        commenter = await user_factory.create(username="commenter")
        comment = Comment(content="原本的留言", post_id=test_post.id, user_id=commenter.id)
        test_session.add(comment)
        post = await test_session.get(Post, test_post.id)
        post.status = PostStatus.DRAFT
        post.content = "改寫中的祕密內容"
        await test_session.commit()
        as_user(client, commenter)

        data = await gql(client, """
            mutation($id: ID!) {
                updateComment(commentId: $id, input: {content: "改過的留言"}) {
                    success comment { content post { title content } }
                }
            }
        """, id=str(comment.id))

        assert data["data"]["updateComment"] == {
            "success": True, "comment": {"content": "改過的留言", "post": None},
        }

    async def test_author_still_sees_own_draft_through_comment(self, authenticated_client, test_session, test_post):
        post = await test_session.get(Post, test_post.id)
        post.status = PostStatus.DRAFT
        await test_session.commit()

        data = await gql(authenticated_client,
                         "mutation($id: ID!) { addComment(postId: $id, content: \"自己的草稿\") { post { title } } }",
                         id=str(test_post.id))

        assert data["data"]["addComment"]["post"] == {"title": "Test Post"}


class TestCommentPagination:
    @pytest.fixture
    async def post_with_comments(self, test_session, test_post, test_user):
        test_session.add_all([
            Comment(content=f"留言 {i}", post_id=test_post.id, user_id=test_user.id) for i in range(5)
        ])
        await test_session.commit()
        return test_post

    @pytest.mark.parametrize("arguments, expected", [
        ("limit: 2", 2),
        ("limit: 0", 1),      # 以前 0 被當成「沒有指定」而回傳全部
        ("limit: -1", 1),     # 以前變成資料庫錯誤
        ("limit: 2, offset: -5", 2),
        ("limit: 1000", 5),
        ("offset: 3", 2),
    ])
    async def test_limit_and_offset_are_clamped(self, client, post_with_comments, arguments, expected):
        data = await gql(client, "query($id: ID!) { post(id: $id) { comments(%s) { content } } }" % arguments,
                         id=str(post_with_comments.id))

        assert "errors" not in data
        assert len(data["data"]["post"]["comments"]) == expected


class TestPostSearchWildcards:
    @pytest.mark.parametrize("term", ["%", "_"])
    async def test_like_wildcards_are_literal(self, client, test_post, term):
        data = await gql(client, "query($s: String) { posts(search: $s) { pageInfo { totalCount } } }", s=term)

        assert data["data"]["posts"]["pageInfo"]["totalCount"] == 0


class TestAvatarUrl:
    @pytest.mark.parametrize("url", [
        "https://img.example.website/a.png",
        "https://cdn.example.photography/a.png",
    ])
    async def test_long_tld_is_accepted(self, authenticated_client, url):
        data = await gql(authenticated_client,
                         "mutation($url: String) { updateMe(input: {avatarUrl: $url}) { avatarUrl } }", url=url)

        assert data["data"]["updateMe"]["avatarUrl"] == url


class TestLikeReturnsPost:
    """likePost／unlikePost 要回傳文章的最新狀態，前端靠它更新快取（以前永遠是 null）"""

    LIKE = "mutation($id: ID!) { likePost(postId: $id) { success post { id likesCount isLiked } } }"
    UNLIKE = "mutation($id: ID!) { unlikePost(postId: $id) { success post { id likesCount isLiked } } }"

    async def test_like_and_unlike_return_fresh_counts(self, authenticated_client, test_post):
        post_id = str(test_post.id)

        liked = await gql(authenticated_client, self.LIKE, id=post_id)
        assert liked["data"]["likePost"] == {
            "success": True, "post": {"id": test_post.id, "likesCount": 1, "isLiked": True},
        }

        unliked = await gql(authenticated_client, self.UNLIKE, id=post_id)
        assert unliked["data"]["unlikePost"] == {
            "success": True, "post": {"id": test_post.id, "likesCount": 0, "isLiked": False},
        }

    async def test_duplicate_like_still_returns_real_state(self, authenticated_client, test_post):
        """畫面顯示未按讚、實際已按過（例如另一個分頁按的）：回應要能把畫面校正回來"""
        post_id = str(test_post.id)
        await gql(authenticated_client, self.LIKE, id=post_id)

        again = await gql(authenticated_client, self.LIKE, id=post_id)

        assert again["data"]["likePost"] == {
            "success": False, "post": {"id": test_post.id, "likesCount": 1, "isLiked": True},
        }
