"""
WebSocket 上的資料庫 session（app/graphql/stream_scope.py）

WebSocket 的 context 整條連線只建立一次。session 如果跟著活到斷線：
- 每條連線各占一條資料庫連線，連線池（30 條）很快被占滿，一般 HTTP 請求全部卡住
- DataLoader 的快取跨事件沿用，訂閱者收到過期的資料

這裡走真正的 WebSocket 連線（graphql-transport-ws 協定），確認每送出一筆結果就釋放連線。
測試資料庫的 engine 使用 NullPool，連線一釋放就會關閉，所以直接數 PostgreSQL 上的連線數即可。
"""
import asyncio

import asyncpg
import pytest
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.database import create_session_factory
from app.core.security import create_access_token
from app.graphql.subscriptions.comment import CommentEvent
from app.graphql.subscriptions.post import PostEvent
from app.graphql.subscriptions.user_status import UserStatusEvent
from app.graphql.types.post import PostType
from app.main import app
from app.models.post import Post
from app.services.comment import CommentService
from tests.conftest import override_db_dependencies


@pytest.fixture
def ws_client(test_engine):
    """連到測試資料庫的 WebSocket 客戶端"""
    override_db_dependencies(test_engine)
    yield TestClient(app)
    app.dependency_overrides.clear()


async def count_other_connections() -> int:
    """測試資料庫上，除了這個查詢自己以外的連線數"""
    conn = await asyncpg.connect(
        host=settings.DB_HOST, port=settings.DB_PORT, user=settings.DB_USER,
        password=settings.DB_PASSWORD, database=settings.TEST_DB_NAME,
    )
    try:
        return await conn.fetchval(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
            settings.TEST_DB_NAME,
        )
    finally:
        await conn.close()


async def wait_until(condition):
    async def poll():
        while not condition():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout=2)


def post_type(post: Post) -> PostType:
    """不帶預載入關聯的 PostType：author、tags 等欄位都得在解析時查資料庫"""
    return PostType(
        id=post.id, title=post.title, slug=post.slug, content=post.content,
        status=post.status, author_id=post.author_id,
        created_at=post.created_at, updated_at=post.updated_at, published_at=post.published_at,
    )


def connect(ws, token: str | None = None):
    payload = {"Authorization": f"Bearer {token}"} if token else {}
    ws.send_json({"type": "connection_init", "payload": payload})
    assert ws.receive_json()["type"] == "connection_ack"


def subscribe(ws, query: str, operation_id: str = "1"):
    ws.send_json({"id": operation_id, "type": "subscribe", "payload": {"query": query}})


def test_query_over_websocket_releases_connection(ws_client, test_post):
    """WebSocket 也能執行一般查詢；查完就要還連線，不能占到斷線為止"""
    with ws_client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        connect(ws)
        subscribe(ws, "{ posts { edges { node { title likesCount } } } }")

        message = ws.receive_json()
        assert message["payload"]["data"]["posts"]["edges"] == [
            {"node": {"title": "Test Post", "likesCount": 0}}
        ]
        assert ws.receive_json() == {"id": "1", "type": "complete"}

        # WebSocket 還開著，但已經沒有任何資料庫連線
        assert ws.portal.call(count_other_connections) == 0


def test_user_status_subscription_does_not_hold_connection(ws_client, test_user):
    """userStatusChanged 訂閱開始時要查 username，查完就還連線"""
    token = create_access_token(data={"sub": str(test_user.id)})
    with ws_client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        connect(ws, token)
        subscribe(ws, "subscription { userStatusChanged { username status } }")

        # 第一個事件是自己上線
        assert ws.receive_json()["payload"]["data"]["userStatusChanged"] == {
            "username": "testuser", "status": "ONLINE"
        }

        assert ws.portal.call(count_other_connections) == 0
    # 斷線後清掉在線狀態，不影響其他測試
    assert UserStatusEvent.get_online_users() == []


def test_subscription_event_resolves_database_fields_concurrently(ws_client, test_post):
    """
    訂閱事件裡同一層有多個要查資料庫的欄位（各自的 DataLoader 同時送出查詢）。
    session 還沒有連線時同時查詢會被 SQLAlchemy 拒絕，整個事件變成 data: null。
    """
    query = """
        subscription {
            postPublished {
                title likesCount totalComments
                author { username followersCount followingCount }
                tags { name }
            }
        }
    """
    with ws_client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        connect(ws)
        subscribe(ws, query)
        ws.portal.call(wait_until, lambda: len(PostEvent._subscribers) == 1)

        ws.portal.call(PostEvent.publish_post, post_type(test_post))

        message = ws.receive_json()
        assert "errors" not in message["payload"]
        assert message["payload"]["data"]["postPublished"] == {
            "title": "Test Post",
            "likesCount": 0,
            "totalComments": 0,
            "author": {"username": "testuser", "followersCount": 0, "followingCount": 0},
            "tags": [],
        }
        # 事件送出後連線已經歸還
        assert ws.portal.call(count_other_connections) == 0


def test_each_subscription_event_reads_fresh_data(ws_client, test_engine, test_user, test_post):
    """DataLoader 的快取不能跨事件沿用：第二則留言的 totalComments 要是 2，不是第一次查到的 1"""
    session_factory = create_session_factory(test_engine)

    async def add_comment(content: str):
        """模擬 addComment mutation：寫入留言後發布事件（附上文章，讓訂閱者能查 post 的欄位）"""
        from app.graphql.types.comment import Comment as CommentType

        async with session_factory() as session:
            comment = await CommentService.create_comment(session, test_post.id, content, test_user.id)
            await CommentEvent.publish(
                str(test_post.id), CommentType.from_model(comment, post=post_type(test_post))
            )

    query = 'subscription { commentAdded(postId: "%d") { content post { totalComments } } }' % test_post.id
    with ws_client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        connect(ws)
        subscribe(ws, query)
        ws.portal.call(wait_until, lambda: str(test_post.id) in CommentEvent._subscribers)

        ws.portal.call(add_comment, "第一則")
        first = ws.receive_json()["payload"]["data"]["commentAdded"]
        ws.portal.call(add_comment, "第二則")
        second = ws.receive_json()["payload"]["data"]["commentAdded"]

    assert first == {"content": "第一則", "post": {"totalComments": 1}}
    assert second == {"content": "第二則", "post": {"totalComments": 2}}


def test_concurrent_operations_on_one_connection_do_not_share_session(ws_client, test_post):
    """同一條 WebSocket 上同時進行的多個操作各有自己的 session，一個結束不會關掉另一個正在用的"""
    with ws_client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        connect(ws)
        for i in range(5):
            subscribe(ws, "{ posts { edges { node { title likesCount author { followersCount } } } } }", str(i))

        results = {}
        while len(results) < 5:
            message = ws.receive_json()
            if message["type"] == "next":
                results[message["id"]] = message["payload"]

        assert all("errors" not in payload for payload in results.values())
        assert all(
            payload["data"]["posts"]["edges"][0]["node"]["title"] == "Test Post"
            for payload in results.values()
        )
