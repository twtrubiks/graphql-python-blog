import pytest
import asyncio
from datetime import datetime
from app.graphql.subscriptions.user_status import (
    UserStatusEvent,
    UserStatusSubscription,
    UserStatus,
    OnlineUserInfo,
)
from app.graphql.queries.user import get_online_users
from app.core.database import create_session_factory
from tests.utils import FakeSubscriptionInfo


@pytest.mark.asyncio
class TestUserStatusSubscription:
    """測試用戶狀態變更通知功能"""
    
    async def test_user_online_status_notification(self):
        """測試用戶上線狀態變更通知"""
        user_id = "user1"
        username = "testuser"
        
        # 訂閱狀態變更
        queue = UserStatusEvent.subscribe()
        
        # 發布上線狀態
        await UserStatusEvent.publish_status_change(
            user_id=user_id,
            username=username,
            status=UserStatus.ONLINE
        )
        
        # 檢查是否收到通知
        status_change = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert status_change.user_id == user_id
        assert status_change.username == username
        assert status_change.status == UserStatus.ONLINE
        assert isinstance(status_change.timestamp, datetime)
        
        # 驗證狀態已更新
        assert UserStatusEvent.get_user_status(user_id) == UserStatus.ONLINE
        
        # 清理
        UserStatusEvent.unsubscribe(queue)
    
    async def test_user_offline_status_notification(self):
        """測試用戶離線狀態變更通知"""
        user_id = "user2"
        username = "testuser2"
        
        # 訂閱狀態變更
        queue = UserStatusEvent.subscribe()
        
        # 先設置為上線
        await UserStatusEvent.publish_status_change(
            user_id=user_id,
            username=username,
            status=UserStatus.ONLINE
        )
        
        # 清空 queue
        await asyncio.wait_for(queue.get(), timeout=1.0)
        
        # 發布離線狀態
        await UserStatusEvent.publish_status_change(
            user_id=user_id,
            username=username,
            status=UserStatus.OFFLINE
        )
        
        # 檢查是否收到離線通知
        status_change = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert status_change.user_id == user_id
        assert status_change.username == username
        assert status_change.status == UserStatus.OFFLINE
        
        # 驗證狀態已更新
        assert UserStatusEvent.get_user_status(user_id) == UserStatus.OFFLINE
        
        # 清理
        UserStatusEvent.unsubscribe(queue)
    
    async def test_status_sync_accuracy(self):
        """測試狀態同步準確性"""
        users = [
            ("user1", "alice", UserStatus.ONLINE),
            ("user2", "bob", UserStatus.OFFLINE),
            ("user3", "charlie", UserStatus.ONLINE),
        ]
        
        # 訂閱狀態變更
        queue = UserStatusEvent.subscribe()
        
        # 發布多個用戶狀態
        for user_id, username, status in users:
            await UserStatusEvent.publish_status_change(
                user_id=user_id,
                username=username,
                status=status
            )
        
        # 驗證每個狀態都被正確記錄
        for user_id, _, expected_status in users:
            actual_status = UserStatusEvent.get_user_status(user_id)
            assert actual_status == expected_status
        
        # 驗證收到了所有狀態變更通知
        received_changes = []
        for _ in users:
            change = await asyncio.wait_for(queue.get(), timeout=1.0)
            received_changes.append(change)
        
        assert len(received_changes) == len(users)
        
        # 清理
        UserStatusEvent.unsubscribe(queue)
    
    async def test_multiple_subscribers(self):
        """測試多個訂閱者同時接收狀態變更"""
        user_id = "user1"
        username = "testuser"
        
        # 多個訂閱者
        queue1 = UserStatusEvent.subscribe()
        queue2 = UserStatusEvent.subscribe()
        queue3 = UserStatusEvent.subscribe()
        
        # 發布狀態變更
        await UserStatusEvent.publish_status_change(
            user_id=user_id,
            username=username,
            status=UserStatus.ONLINE
        )
        
        # 所有訂閱者都應該收到通知
        change1 = await asyncio.wait_for(queue1.get(), timeout=1.0)
        change2 = await asyncio.wait_for(queue2.get(), timeout=1.0)
        change3 = await asyncio.wait_for(queue3.get(), timeout=1.0)
        
        assert change1.user_id == user_id
        assert change2.user_id == user_id
        assert change3.user_id == user_id
        
        # 清理
        UserStatusEvent.unsubscribe(queue1)
        UserStatusEvent.unsubscribe(queue2)
        UserStatusEvent.unsubscribe(queue3)
    
    async def test_user_status_subscription_resolver(self, test_engine, user_factory):
        """測試 GraphQL subscription resolver"""
        subscription = UserStatusSubscription()

        # 訂閱者身分來自已認證的 context，username 由資料庫查出；
        # 多建一個使用者，查詢條件寫錯（例如查到別人）才會被發現
        await user_factory.create(username="someone_else")
        subscriber = await user_factory.create(username="subscriber_user")
        subscriber_id = str(subscriber.id)
        # 另一個在線用戶，用來確認訂閱者斷線時會廣播 OFFLINE
        observer = UserStatusEvent.subscribe()
        subscribers_before = list(UserStatusEvent._subscribers)
        subscription_gen = subscription.user_status_changed(
            info=FakeSubscriptionInfo(user_id=subscriber.id, session_factory=create_session_factory(test_engine))
        )

        # 在另一個協程中發布狀態變更（由另一個用戶）
        async def publish_status_changes():
            await asyncio.sleep(0.1)
            await UserStatusEvent.publish_status_change(
                user_id="user1",
                username="alice",
                status=UserStatus.ONLINE
            )

        # 啟動發布任務
        publish_task = asyncio.create_task(publish_status_changes())

        # 第一個事件是訂閱者自己的 ONLINE 狀態
        status_change = await anext(subscription_gen)
        assert status_change.user_id == subscriber_id
        assert status_change.username == "subscriber_user"
        assert status_change.status == UserStatus.ONLINE

        # 第二個事件是其他用戶的狀態變更
        status_change = await anext(subscription_gen)
        assert status_change.user_id == "user1"
        assert status_change.username == "alice"
        assert status_change.status == UserStatus.ONLINE

        # 清理：client 斷線（aclose）時要取消訂閱，並廣播離線
        await publish_task
        assert len(UserStatusEvent._subscribers) == len(subscribers_before) + 1
        await subscription_gen.aclose()
        assert UserStatusEvent._subscribers == subscribers_before
        assert UserStatusEvent.get_user_status(subscriber_id) == UserStatus.OFFLINE

        events = []
        while not observer.empty():
            events.append(observer.get_nowait())
        assert [(e.user_id, e.status) for e in events] == [
            (subscriber_id, UserStatus.ONLINE),
            ("user1", UserStatus.ONLINE),
            (subscriber_id, UserStatus.OFFLINE),
        ]
        UserStatusEvent.unsubscribe(observer)

    async def test_subscription_requires_authentication(self):
        """未認證（context.user_id 為 None）時應拒絕訂閱"""
        subscription = UserStatusSubscription()

        subscription_gen = subscription.user_status_changed(
            info=FakeSubscriptionInfo(user_id=None)
        )

        with pytest.raises(Exception, match="^Authentication required$"):
            await anext(subscription_gen)

    async def test_subscription_rejects_unknown_user(self, test_engine):
        """token 有效但使用者已不存在時，拒絕訂閱，也不能廣播上線"""
        subscription = UserStatusSubscription()
        subscribers_before = list(UserStatusEvent._subscribers)

        subscription_gen = subscription.user_status_changed(
            info=FakeSubscriptionInfo(user_id=999999, session_factory=create_session_factory(test_engine))
        )

        with pytest.raises(Exception, match="^Authentication required$"):
            await anext(subscription_gen)
        assert UserStatusEvent._subscribers == subscribers_before
        assert UserStatusEvent.get_user_status("999999") == UserStatus.OFFLINE

    async def test_subscription_rejects_disabled_user(self, test_engine, user_factory):
        """帳號被停用後，尚未過期的 token 不能再訂閱，也不會顯示為在線"""
        disabled = await user_factory.create(username="disabled_user", is_active=False)
        subscription = UserStatusSubscription()
        subscribers_before = list(UserStatusEvent._subscribers)

        subscription_gen = subscription.user_status_changed(
            info=FakeSubscriptionInfo(user_id=disabled.id, session_factory=create_session_factory(test_engine))
        )

        with pytest.raises(Exception, match="^Authentication required$"):
            await anext(subscription_gen)
        assert UserStatusEvent._subscribers == subscribers_before
        assert UserStatusEvent.get_user_status(str(disabled.id)) == UserStatus.OFFLINE

    async def test_status_change_timestamp_is_timezone_aware(self):
        """timestamp 要帶時區：沒有時區的時間字串會被瀏覽器當成使用者的本地時間"""
        queue = UserStatusEvent.subscribe()
        try:
            await UserStatusEvent.publish_status_change("tz_user", "tz", UserStatus.ONLINE)
            change = queue.get_nowait()
        finally:
            UserStatusEvent.unsubscribe(queue)
            UserStatusEvent._user_status.pop("tz_user", None)

        assert change.timestamp.utcoffset() is not None
    
    async def test_default_offline_status(self):
        """測試預設離線狀態"""
        # 未設置過狀態的用戶應該返回離線
        assert UserStatusEvent.get_user_status("unknown_user") == UserStatus.OFFLINE

    async def test_user_connected_and_disconnected(self):
        """測試用戶連線和斷線狀態追蹤"""
        user_id = "conn_user"
        username = "connection_test"

        # 訂閱狀態變更
        queue = UserStatusEvent.subscribe()

        # 用戶第一次連線 - 應該發送 ONLINE
        await UserStatusEvent.user_connected(user_id, username)
        status_change = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert status_change.status == UserStatus.ONLINE
        assert UserStatusEvent.get_user_status(user_id) == UserStatus.ONLINE

        # 用戶第二次連線（多分頁）- 不應該發送新狀態
        await UserStatusEvent.user_connected(user_id, username)
        # queue 應該是空的（沒有新事件）
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(queue.get(), timeout=0.1)

        # 用戶關閉一個分頁 - 不應該發送 OFFLINE
        await UserStatusEvent.user_disconnected(user_id)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(queue.get(), timeout=0.1)

        # 用戶關閉最後一個分頁 - 應該發送 OFFLINE
        await UserStatusEvent.user_disconnected(user_id)
        status_change = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert status_change.status == UserStatus.OFFLINE
        assert UserStatusEvent.get_user_status(user_id) == UserStatus.OFFLINE

        # 清理
        UserStatusEvent.unsubscribe(queue)

    async def test_disconnected_user_entries_cleaned_up(self):
        """測試用戶完全斷線後，內部字典的記錄被清除（避免無上限累積）"""
        user_id = "cleanup_user"
        username = "cleanup_test"

        # 連線兩次（多分頁）
        await UserStatusEvent.user_connected(user_id, username)
        await UserStatusEvent.user_connected(user_id, username)
        assert user_id in UserStatusEvent._user_connections
        assert user_id in UserStatusEvent._user_info
        assert user_id in UserStatusEvent._user_status

        # 關閉一個分頁：仍有連線，記錄保留
        await UserStatusEvent.user_disconnected(user_id)
        assert user_id in UserStatusEvent._user_connections

        # 關閉最後一個分頁：記錄應被清除
        await UserStatusEvent.user_disconnected(user_id)
        assert user_id not in UserStatusEvent._user_connections
        assert user_id not in UserStatusEvent._user_info
        assert user_id not in UserStatusEvent._user_status

        # 查詢狀態仍應回報 OFFLINE（預設值）
        assert UserStatusEvent.get_user_status(user_id) == UserStatus.OFFLINE

    async def test_disconnect_without_connection_is_ignored(self):
        """沒有連線紀錄的斷線（例如重複呼叫）不廣播、不留下紀錄，之後上線照常廣播 ONLINE"""
        user_id = "never_connected"
        queue = UserStatusEvent.subscribe()
        try:
            await UserStatusEvent.user_disconnected(user_id)

            assert queue.empty()
            assert user_id not in UserStatusEvent._user_connections

            await UserStatusEvent.user_connected(user_id, "late_user")
            change = queue.get_nowait()
            assert (change.user_id, change.username, change.status) == (user_id, "late_user", UserStatus.ONLINE)
        finally:
            UserStatusEvent.unsubscribe(queue)
            await UserStatusEvent.user_disconnected(user_id)

    async def test_get_online_users(self):
        """測試獲取在線用戶列表"""
        # 設置一些用戶狀態
        await UserStatusEvent.user_connected("online1", "user1")
        await UserStatusEvent.user_connected("online2", "user2")

        # 獲取在線用戶列表
        online_users = UserStatusEvent.get_online_users()
        assert "online1" in online_users
        assert "online2" in online_users

        # 用戶離線後應該從列表中移除
        await UserStatusEvent.user_disconnected("online1")
        online_users = UserStatusEvent.get_online_users()
        assert "online1" not in online_users
        assert "online2" in online_users

    async def test_get_online_users_query_resolver(self):
        """測試 get_online_users GraphQL query resolver 返回 OnlineUserInfo 列表"""
        # 清理之前的狀態
        UserStatusEvent._user_status.clear()
        UserStatusEvent._user_connections.clear()
        UserStatusEvent._user_info.clear()

        # 設置一些用戶為在線狀態
        await UserStatusEvent.user_connected("query_user1", "alice")
        await UserStatusEvent.user_connected("query_user2", "bob")

        # 使用 mock info 呼叫 resolver
        class MockInfo:
            pass

        result = get_online_users(MockInfo())

        # 驗證返回類型和內容
        assert len(result) == 2
        assert all(isinstance(item, OnlineUserInfo) for item in result)

        user_ids = [str(item.user_id) for item in result]
        usernames = [item.username for item in result]

        assert "query_user1" in user_ids
        assert "query_user2" in user_ids
        assert "alice" in usernames
        assert "bob" in usernames

        # 清理測試狀態
        await UserStatusEvent.user_disconnected("query_user1")
        await UserStatusEvent.user_disconnected("query_user2")