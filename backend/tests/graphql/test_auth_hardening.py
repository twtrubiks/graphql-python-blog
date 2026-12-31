"""登入／註冊的安全性與效能：bcrypt 不卡 event loop、不洩漏帳號是否存在、email 欄位不造成 N+1"""
import threading

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select

import app.core.security as security
from app.models.user import User
from tests.factories import UserFactory

LOGIN = """
mutation Login($email: String!, $password: String!) {
    login(email: $email, password: $password) { token user { id email username } }
}
"""
REGISTER = """
mutation Register($email: String!, $password: String!, $username: String!) {
    register(email: $email, password: $password, username: $username) { token user { id email username } }
}
"""


async def login(client: AsyncClient, email: str, password: str) -> dict:
    response = await client.post("/graphql", json={"query": LOGIN, "variables": {"email": email, "password": password}})
    return response.json()


async def register(client: AsyncClient, email: str, username: str, password: str = "Password123") -> dict:
    response = await client.post("/graphql", json={
        "query": REGISTER, "variables": {"email": email, "username": username, "password": password},
    })
    return response.json()


def record_bcrypt_threads(monkeypatch) -> list[bool]:
    """記錄每次 bcrypt 運算是否在 event loop 所在的 thread 執行"""
    loop_thread = threading.current_thread()
    on_loop_thread: list[bool] = []
    original_checkpw, original_hashpw = security.bcrypt.checkpw, security.bcrypt.hashpw

    def checkpw(*args):
        on_loop_thread.append(threading.current_thread() is loop_thread)
        return original_checkpw(*args)

    def hashpw(*args):
        on_loop_thread.append(threading.current_thread() is loop_thread)
        return original_hashpw(*args)

    monkeypatch.setattr(security.bcrypt, "checkpw", checkpw)
    monkeypatch.setattr(security.bcrypt, "hashpw", hashpw)
    return on_loop_thread


class TestBcryptDoesNotBlockEventLoop:
    """bcrypt 一次約 0.2 秒且是同步運算，在 event loop 的 thread 執行會讓所有其他請求一起停住"""

    async def test_login_verifies_password_in_worker_thread(self, client, test_session, monkeypatch):
        await UserFactory.create(test_session, email="a@example.com", password="Password123")
        await test_session.commit()
        calls = record_bcrypt_threads(monkeypatch)

        data = await login(client, "a@example.com", "Password123")

        assert "errors" not in data
        assert calls == [False]

    async def test_register_hashes_password_in_worker_thread(self, client, monkeypatch):
        calls = record_bcrypt_threads(monkeypatch)

        data = await register(client, "new@example.com", "newuser")

        assert "errors" not in data
        assert calls == [False]


class TestLoginDoesNotRevealAccountExistence:
    async def test_unknown_email_still_runs_bcrypt(self, client, monkeypatch):
        """帳號不存在時也要比對一次雜湊，否則回應快了幾十倍，可以用時間差列舉已註冊的 email"""
        calls = record_bcrypt_threads(monkeypatch)

        data = await login(client, "nobody@example.com", "Password123")

        assert data["errors"][0]["message"] == "Invalid email or password"
        assert len(calls) == 1

    @pytest.mark.parametrize("email", ["a@example.com", "nobody@example.com"])
    async def test_password_longer_than_bcrypt_limit(self, client, test_session, email):
        """
        bcrypt 5 遇到超過 72 bytes 的密碼會拋出 ValueError。
        帳號存在才會走到 bcrypt，錯誤訊息不一樣就等於告訴對方帳號存在。
        """
        await UserFactory.create(test_session, email="a@example.com", password="Password123")
        await test_session.commit()

        data = await login(client, email, "A1" + "a" * 80)

        assert data["errors"][0]["message"] == "Invalid email or password"

    async def test_register_rejects_password_longer_than_bcrypt_limit(self, client):
        """25 個中文字是 75 bytes，超過 bcrypt 上限；要回報清楚的驗證錯誤而不是 bcrypt 的內部訊息"""
        data = await register(client, "long@example.com", "longuser", "Aa1" + "密" * 25)

        assert data["errors"][0]["message"] == "Password must be at most 72 bytes long"


class TestAuthPayloadEmail:
    """登入／註冊的請求本身沒有 Authorization header，但回傳的 user 就是自己，應該看得到 email"""

    async def test_login_returns_own_email(self, client, test_session):
        await UserFactory.create(test_session, email="a@example.com", password="Password123")
        await test_session.commit()

        data = await login(client, "a@example.com", "Password123")

        assert data["data"]["login"]["user"]["email"] == "a@example.com"

    async def test_register_returns_own_email(self, client):
        data = await register(client, "new@example.com", "newuser")

        assert data["data"]["register"]["user"]["email"] == "new@example.com"


class TestEmailIsCaseInsensitive:
    async def test_register_same_email_with_different_case(self, client):
        assert "errors" not in await register(client, "Alice@Example.com", "alice")

        data = await register(client, "alice@example.com", "alice2")

        assert data["errors"][0]["message"] == "Email already registered"

    async def test_email_is_stored_lowercase(self, client, test_session):
        await register(client, "  Alice@Example.com ", "alice")

        assert (await test_session.execute(select(User.email))).scalars().all() == ["alice@example.com"]

    async def test_login_with_different_case(self, client, test_session):
        await UserFactory.create(test_session, email="a@example.com", password="Password123")
        await test_session.commit()

        data = await login(client, "A@Example.COM", "Password123")

        assert data["data"]["login"]["user"]["username"] is not None


class TestRegisterUsernameValidation:
    @pytest.mark.parametrize("username, expected", [
        ("", "Username must be at least 3 characters long"),
        ("   ", "Username must be at least 3 characters long"),
        ("ab", "Username must be at least 3 characters long"),
        ("a" * 31, "Username must be at most 30 characters long"),
        ("bad name", "Username can only contain letters, numbers and underscores"),
        ("<script>", "Username can only contain letters, numbers and underscores"),
    ])
    async def test_invalid_username(self, client, username, expected):
        data = await register(client, "new@example.com", username)

        assert data["errors"][0]["message"] == expected

    async def test_username_is_stripped(self, client):
        """ " alice" 不能註冊成和 alice 看起來一樣的另一個帳號"""
        assert "errors" not in await register(client, "a@example.com", "alice")

        data = await register(client, "b@example.com", " alice ")

        assert data["errors"][0]["message"] == "Username already taken"


class TestCurrentUserIsLoadedOnce:
    async def test_email_field_does_not_cause_n_plus_one(self, authenticated_client, test_engine, test_session):
        """email 的權限檢查逐欄位執行；每次都重查目前使用者的話，50 個使用者就多 50 次查詢"""
        for _ in range(20):
            await UserFactory.create(test_session)
        await test_session.commit()
        statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(test_engine.sync_engine, "before_cursor_execute", record)
        try:
            response = await authenticated_client.post("/graphql", json={"query": "{ users { id email } }"})
        finally:
            event.remove(test_engine.sync_engine, "before_cursor_execute", record)

        users = response.json()["data"]["users"]
        assert len(users) == 21
        # 只看得到自己的 email
        assert [u["email"] for u in users if u["email"]] == ["test@example.com"]
        # 使用者列表 1 次 + 目前使用者 1 次
        assert len(statements) == 2
