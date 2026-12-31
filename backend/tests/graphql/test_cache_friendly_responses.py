"""
回傳「被異動的物件」讓前端的正規化快取（Houdini）可以自動更新畫面。

前端以 `型別:id` 當快取的 key。mutation／訂閱事件只要帶著被異動物件的 id 和新的欄位值，
所有顯示這個物件的頁面就會一起更新，不必各頁自己改變數或重新查詢。
"""
import pytest
from httpx import AsyncClient

from app.graphql.subscriptions.comment import CommentDeletedEvent
from app.models.post import PostStatus
from tests.factories import CommentFactory, PostFactory, UserFactory


@pytest.mark.asyncio
class TestPostIdIsGraphQLID:
    """PostType.id 與其他型別一致，都是 ID（JSON 裡是字串）"""

    async def test_post_id_is_serialized_as_string(self, client: AsyncClient, test_post):
        response = await client.post(
            "/graphql",
            json={"query": "query($id: ID!) { post(id: $id) { id } }", "variables": {"id": str(test_post.id)}},
        )
        assert response.json()["data"]["post"]["id"] == str(test_post.id)

    async def test_post_id_type_in_schema(self, client: AsyncClient):
        query = '{ __type(name: "PostType") { fields { name type { kind ofType { name } } } } }'
        response = await client.post("/graphql", json={"query": query})
        fields = {f["name"]: f["type"] for f in response.json()["data"]["__type"]["fields"]}
        assert fields["id"]["ofType"]["name"] == "ID"

    async def test_search_union_can_select_id_on_both_types(self, client: AsyncClient, test_post):
        """id 型別一致後，union 的兩個分支可以直接選 id，不必各取別名"""
        query = """
        query {
            search(term: "Test") {
                __typename
                ... on PostType { id }
                ... on UserType { id }
            }
        }
        """
        response = await client.post("/graphql", json={"query": query})
        data = response.json()
        assert "errors" not in data
        assert {"__typename": "PostType", "id": str(test_post.id)} in data["data"]["search"]


@pytest.mark.asyncio
class TestDeletePostReturnsDeletedId:
    async def test_delete_post_returns_deleted_id(self, authenticated_client: AsyncClient, test_post):
        mutation = "mutation($id: ID!) { deletePost(id: $id) { success deletedId } }"
        response = await authenticated_client.post(
            "/graphql", json={"query": mutation, "variables": {"id": str(test_post.id)}}
        )
        data = response.json()
        assert "errors" not in data
        assert data["data"]["deletePost"] == {"success": True, "deletedId": str(test_post.id)}


@pytest.mark.asyncio
class TestUnfollowReturnsUser:
    UNFOLLOW = """
    mutation($userId: ID!) {
        unfollowUser(userId: $userId) {
            success
            user { id followersCount isFollowedByMe }
        }
    }
    """

    async def test_unfollow_returns_user_with_updated_state(
        self, authenticated_client: AsyncClient, test_session
    ):
        other = await UserFactory.create(test_session)
        await test_session.commit()

        follow = "mutation($userId: ID!) { followUser(userId: $userId) { success } }"
        response = await authenticated_client.post(
            "/graphql", json={"query": follow, "variables": {"userId": str(other.id)}}
        )
        assert response.json()["data"]["followUser"]["success"] is True

        response = await authenticated_client.post(
            "/graphql", json={"query": self.UNFOLLOW, "variables": {"userId": str(other.id)}}
        )
        data = response.json()
        assert "errors" not in data
        assert data["data"]["unfollowUser"] == {
            "success": True,
            "user": {"id": str(other.id), "followersCount": 0, "isFollowedByMe": False},
        }

    async def test_unfollow_when_not_following_still_returns_current_state(
        self, authenticated_client: AsyncClient, test_session
    ):
        """畫面上的狀態可能已過期（例如在另一個分頁取消過），回傳目前狀態讓畫面校正回來"""
        other = await UserFactory.create(test_session)
        await test_session.commit()

        response = await authenticated_client.post(
            "/graphql", json={"query": self.UNFOLLOW, "variables": {"userId": str(other.id)}}
        )
        result = response.json()["data"]["unfollowUser"]
        assert result["success"] is False
        assert result["user"] == {"id": str(other.id), "followersCount": 0, "isFollowedByMe": False}

    async def test_unfollow_unknown_user_returns_no_user(self, authenticated_client: AsyncClient):
        response = await authenticated_client.post(
            "/graphql", json={"query": self.UNFOLLOW, "variables": {"userId": "999999"}}
        )
        result = response.json()["data"]["unfollowUser"]
        assert result["success"] is False
        assert result["user"] is None


@pytest.mark.asyncio
class TestDeleteCommentReturnsDeletedIdAndPost:
    DELETE = """
    mutation($commentId: ID!) {
        deleteComment(commentId: $commentId) {
            success
            deletedId
            post { id totalComments }
        }
    }
    """

    async def test_delete_comment_returns_comment_and_post_count(
        self, authenticated_client: AsyncClient, test_session, test_user, test_post
    ):
        kept = await CommentFactory.create(test_session, post_id=test_post.id, user_id=test_user.id)
        doomed = await CommentFactory.create(test_session, post_id=test_post.id, user_id=test_user.id)
        await test_session.commit()

        response = await authenticated_client.post(
            "/graphql", json={"query": self.DELETE, "variables": {"commentId": str(doomed.id)}}
        )
        data = response.json()
        assert "errors" not in data
        assert data["data"]["deleteComment"] == {
            "success": True,
            "deletedId": str(doomed.id),
            "post": {"id": str(test_post.id), "totalComments": 1},
        }
        assert kept.id != doomed.id

    async def test_delete_event_carries_post_for_public_post(
        self, authenticated_client: AsyncClient, test_session, test_user, test_post
    ):
        comment = await CommentFactory.create(test_session, post_id=test_post.id, user_id=test_user.id)
        await test_session.commit()

        queue = CommentDeletedEvent.subscribe(str(test_post.id))
        try:
            await authenticated_client.post(
                "/graphql", json={"query": self.DELETE, "variables": {"commentId": str(comment.id)}}
            )
            payload = queue.get_nowait()
        finally:
            CommentDeletedEvent.unsubscribe(str(test_post.id), queue)

        assert payload.comment_id == str(comment.id)
        assert payload.post is not None
        assert payload.post.id == str(test_post.id)

    async def test_delete_event_hides_post_that_is_not_public(
        self, authenticated_client: AsyncClient, test_session, test_user
    ):
        """事件會送給所有訂閱者，草稿不能隨事件流出去"""
        draft = await PostFactory.create(test_session, author_id=test_user.id, status=PostStatus.DRAFT)
        comment = await CommentFactory.create(test_session, post_id=draft.id, user_id=test_user.id)
        await test_session.commit()

        queue = CommentDeletedEvent.subscribe(str(draft.id))
        try:
            response = await authenticated_client.post(
                "/graphql", json={"query": self.DELETE, "variables": {"commentId": str(comment.id)}}
            )
            payload = queue.get_nowait()
        finally:
            CommentDeletedEvent.unsubscribe(str(draft.id), queue)

        assert payload.post is None
        # 作者自己看得到自己的草稿
        assert response.json()["data"]["deleteComment"]["post"]["id"] == str(draft.id)


@pytest.mark.asyncio
class TestConnectionHasRelayFields:
    """
    文章清單補齊 Relay connection 的欄位：edges.cursor、pageInfo.startCursor／endCursor。

    前端的 Houdini 把 edges { node } 形狀的欄位當成 connection，
    標了 @list 之後會自動多查這三個欄位；少了任何一個，整個查詢會被拒絕。
    分頁本身仍然是 page／limit。
    """

    async def test_edges_have_cursor(self, client: AsyncClient, test_post):
        response = await client.post(
            "/graphql", json={"query": "{ posts { edges { cursor node { id } } } }"}
        )
        data = response.json()
        assert "errors" not in data
        assert data["data"]["posts"]["edges"] == [
            {"cursor": str(test_post.id), "node": {"id": str(test_post.id)}}
        ]

    async def test_page_info_has_start_and_end_cursor(self, client: AsyncClient, test_session, test_user):
        posts = [
            await PostFactory.create(test_session, author_id=test_user.id, status=PostStatus.PUBLISHED)
            for _ in range(3)
        ]
        await test_session.commit()

        query = "{ posts { edges { cursor } pageInfo { startCursor endCursor } } }"
        data = (await client.post("/graphql", json={"query": query})).json()
        assert "errors" not in data
        cursors = [edge["cursor"] for edge in data["data"]["posts"]["edges"]]
        assert sorted(cursors) == sorted(str(post.id) for post in posts)
        assert data["data"]["posts"]["pageInfo"] == {"startCursor": cursors[0], "endCursor": cursors[-1]}

    async def test_empty_list_has_null_cursors(self, client: AsyncClient):
        query = "{ posts { pageInfo { startCursor endCursor } } }"
        data = (await client.post("/graphql", json={"query": query})).json()
        assert data["data"]["posts"]["pageInfo"] == {"startCursor": None, "endCursor": None}
