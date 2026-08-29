"""Authentication service and digest-only persistence verification."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event, select

from packages.auth import (
    AuthenticationService,
    InvalidCredentialsError,
    InvalidSessionError,
    digest_access_token,
)
from packages.domain import AuthSession, Base
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import UserRepository


@pytest.fixture
def database_engine() -> Iterator[Engine]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_registration_hashes_credentials_and_persists_only_token_digest(
    database_engine: Engine,
) -> None:
    factory = create_session_factory(database_engine)
    plaintext = "correct horse battery staple"

    with session_scope(factory) as session:
        result = AuthenticationService(session).register(
            email=" Person@Example.COM ",
            display_name=" Example Person ",
            password=plaintext,
        )
        access_token = result.access_token
        refresh_token = result.refresh_token
        user_id = result.user.id

    with session_scope(factory) as session:
        user = UserRepository(session).get(user_id)
        auth_session = session.scalar(select(AuthSession))
        assert user.email == "person@example.com"
        assert user.password_hash is not None
        assert plaintext not in user.password_hash
        assert auth_session is not None
        assert auth_session.token_hash == digest_access_token(access_token)
        assert access_token != auth_session.token_hash
        assert auth_session.refresh_token_hash == digest_access_token(refresh_token)
        assert refresh_token != auth_session.refresh_token_hash
        assert auth_session.refresh_expires_at is not None
        assert auth_session.refresh_expires_at > auth_session.expires_at


def test_login_authentication_and_logout_are_revocable(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        AuthenticationService(session).register(
            email="person@example.com",
            display_name="Person",
            password="a sufficiently long password",
        )

    with session_scope(factory) as session:
        login = AuthenticationService(session).login(
            email="PERSON@example.com",
            password="a sufficiently long password",
        )
        access_token = login.access_token
        assert AuthenticationService(session).authenticate(access_token).id == login.user.id

    with session_scope(factory) as session:
        AuthenticationService(session).logout(access_token)

    with session_scope(factory) as session, pytest.raises(InvalidSessionError):
        AuthenticationService(session).authenticate(access_token)


def test_invalid_and_legacy_credentials_share_one_safe_failure(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        UserRepository(session).create(email="legacy@example.com", display_name="Legacy")

    for email in ("missing@example.com", "legacy@example.com"):
        with (
            session_scope(factory) as session,
            pytest.raises(InvalidCredentialsError, match="Invalid email or password"),
        ):
            AuthenticationService(session).login(email=email, password="incorrect password")


def test_expired_session_is_rejected(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        result = AuthenticationService(session).register(
            email="expiry@example.com",
            display_name="Expiry",
            password="a sufficiently long password",
        )
        auth_session = session.scalar(select(AuthSession))
        assert auth_session is not None
        auth_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        access_token = result.access_token

    with session_scope(factory) as session, pytest.raises(InvalidSessionError):
        AuthenticationService(session).authenticate(access_token)


def test_refresh_rotation_revokes_prior_access_and_rejects_reuse(
    database_engine: Engine,
) -> None:
    """A refresh credential is single-use and replaces the complete prior session."""

    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        issued = AuthenticationService(session).register(
            email="refresh@example.com",
            display_name="Refresh",
            password="a sufficiently long password",
        )
        old_access = issued.access_token
        old_refresh = issued.refresh_token

    with session_scope(factory) as session:
        rotated = AuthenticationService(session).refresh(old_refresh)
        assert rotated.access_token != old_access
        assert rotated.refresh_token != old_refresh

    with session_scope(factory) as session:
        service = AuthenticationService(session)
        with pytest.raises(InvalidSessionError):
            service.authenticate(old_access)
        with pytest.raises(InvalidSessionError):
            service.refresh(old_refresh)
        assert service.authenticate(rotated.access_token).id == issued.user.id


def test_expired_refresh_credential_is_rejected(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        issued = AuthenticationService(session).register(
            email="refresh-expiry@example.com",
            display_name="Refresh Expiry",
            password="a sufficiently long password",
        )
        auth_session = session.scalar(select(AuthSession))
        assert auth_session is not None
        auth_session.refresh_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    with session_scope(factory) as session, pytest.raises(InvalidSessionError):
        AuthenticationService(session).refresh(issued.refresh_token)
