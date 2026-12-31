"""
WebSocket 訂閱的身分認證，走真正的 WebSocket 連線（graphql-transport-ws 協定）

瀏覽器的 WebSocket API 不能自訂 headers，前端（frontend/src/client.ts）改把 token 放在
connectionParams，也就是 connection_init 訊息的 payload。這條路徑要靠 strawberry 把 payload
交給 context.connection_params，只直接呼叫 resolver 的單元測試驗證不到。
"""
import asyncio
from datetime import datetime

import pytest
from sqlalchemy import update
from starlette.testclient import TestClient

from app.core.security import create_access_token
from app.graphql.subscriptions.followed_user_post import FollowedUserPostEvent
from app.graphql.types.post import PostType
from app.main import app
from app.models.post import PostStatus
from app.models.user import User
from tests.conftest import override_db_dependencies

SUBSCRIPTION = "subscription { followedUserPosted { title } }"


def bearer_token(user_id: int) -> str:
    return f"Bearer {create_access_token(data={'sub': str(user_id)})}"


@pytest.fixture
def ws_client(test_engine):
    """連到測試資料庫的 WebSocket 客戶端（訂閱前會查資料庫確認帳號未停用）"""
    override_db_dependencies(test_engine)
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_post() -> PostType:
    now = datetime.now()
    return PostType(
        id=1, title="追蹤對象的新文章", slug="new-post", content="內容",
        status=PostStatus.PUBLISHED, author_id=7,
        created_at=now, updated_at=now, published_at=now,
    )


async def wait_until_subscribed(user_id: int):
    """在伺服器的事件迴圈裡等訂閱註冊完成，之後發布的文章才收得到"""
    async def poll():
        while user_id not in FollowedUserPostEvent._subscribers:
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout=2)


def open_subscription(ws, connection_params: dict):
    ws.send_json({"type": "connection_init", "payload": connection_params})
    assert ws.receive_json()["type"] == "connection_ack"
    ws.send_json({"id": "1", "type": "subscribe", "payload": {"query": SUBSCRIPTION}})


@pytest.mark.parametrize("where", [
    pytest.param("Authorization", id="connectionParams（前端的寫法）"),
    pytest.param("authorization", id="connectionParams 小寫鍵"),
    pytest.param("header", id="handshake header（非瀏覽器客戶端）"),
])
def test_authenticated_subscriber_receives_followed_user_post(ws_client, test_user, where):
    token = bearer_token(test_user.id)
    headers = {"Authorization": token} if where == "header" else {}
    connection_params = {} if where == "header" else {where: token}

    with ws_client.websocket_connect(
        "/graphql", subprotocols=["graphql-transport-ws"], headers=headers
    ) as ws:
        open_subscription(ws, connection_params)
        ws.portal.call(wait_until_subscribed, test_user.id)

        ws.portal.call(FollowedUserPostEvent.publish_to_followers, [test_user.id], make_post())

        message = ws.receive_json()
        assert message == {
            "id": "1",
            "type": "next",
            "payload": {"data": {"followedUserPosted": {"title": "追蹤對象的新文章"}}},
        }


def test_subscription_with_disabled_account_is_rejected(ws_client, test_engine, test_user):
    """帳號被停用後，尚未過期的 token 不能再開訂閱（HTTP 的 mutation 本來就會擋，兩條路徑要一致）"""
    async def disable():
        async with test_engine.begin() as conn:
            await conn.execute(update(User).where(User.id == test_user.id).values(is_active=False))

    with ws_client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        ws.portal.call(disable)
        open_subscription(ws, {"Authorization": bearer_token(test_user.id)})

        message = ws.receive_json()

    assert message["payload"] == {"data": None, "errors": [{"message": "Authentication required"}]}


def test_subscription_without_token_is_rejected():
    with TestClient(app).websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
        open_subscription(ws, {})

        message = ws.receive_json()

    assert message == {
        "id": "1",
        "type": "next",
        "payload": {"data": None, "errors": [{"message": "Authentication required"}]},
    }


class TestWebSocketOrigin:
    """
    瀏覽器連 WebSocket 時會帶 Origin header。前端（localhost:5173）和後端（localhost:8000）不同來源，
    strawberry 預設會拒絕；沒有帶 Origin 的測試客戶端測不到這件事，所以這裡明確帶上。
    """

    def test_frontend_origin_can_connect(self):
        with TestClient(app).websocket_connect(
            "/graphql", subprotocols=["graphql-transport-ws"], headers={"Origin": "http://localhost:5173"}
        ) as ws:
            ws.send_json({"type": "connection_init", "payload": {}})
            assert ws.receive_json()["type"] == "connection_ack"

    def test_unknown_origin_is_rejected(self):
        """別的網站的頁面不能用使用者的瀏覽器連進來"""
        from starlette.websockets import WebSocketDisconnect

        with pytest.raises(WebSocketDisconnect):
            with TestClient(app).websocket_connect(
                "/graphql", subprotocols=["graphql-transport-ws"], headers={"Origin": "https://evil.example"}
            ):
                pass
