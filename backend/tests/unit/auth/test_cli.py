from contextlib import asynccontextmanager

from kira.auth import cli


async def test_promote_gives_an_existing_account_the_admin_role(monkeypatch) -> None:
    roles: dict[str, str] = {}

    class Accounts:
        async def set_role(self, email: str, role: str) -> bool:
            roles[email] = role
            return email == "admin@org.vn"

    @asynccontextmanager
    async def session():
        yield None

    monkeypatch.setattr(cli, "async_session_factory", session)
    monkeypatch.setattr(cli, "identity_repository", lambda db: Accounts())

    assert await cli.promote(" admin@org.vn ")
    assert not await cli.promote("missing@org.vn")
    assert roles == {"admin@org.vn": "admin", "missing@org.vn": "admin"}
