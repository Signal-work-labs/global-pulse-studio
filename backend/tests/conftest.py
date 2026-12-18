"""Test fixtures and database session overrides for pytest."""
import pytest
import pytest_asyncio
from typing import AsyncGenerator
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app import auth
from app.main import app

# In-memory SQLite for fast, isolated test execution
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@pytest_asyncio.fixture(scope="function")
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Create fresh schema for each test function."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestingSessionLocal() as session:
        yield session

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(scope="function")
async def client(db_session: AsyncSession, isolate_from_local_env, monkeypatch) -> AsyncGenerator[AsyncClient, None]:
    """Signed-in HTTP client wired to FastAPI app with overridden DB session."""
    async def override_get_db():
        yield db_session

    monkeypatch.setattr(auth, "AsyncSessionLocal", TestingSessionLocal)
    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        test_client.cookies.set(auth.SESSION_COOKIE, await auth.issue_session("editor@example.com", 600), domain="testserver.local", path="/")
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def isolate_from_local_env(monkeypatch):
    """Ignore secrets from the developer's backend/.env: test sign-in settings, and no real (billed) API calls."""
    from app.config import settings
    for name in ("GEMINI_API_KEY", "FACTCHECK_API_KEY"):
        monkeypatch.setattr(settings, name, "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(settings, "SESSION_SECRET", "test-session-secret")
    monkeypatch.setattr(settings, "AUTH_ALLOWED_EMAILS", ["Editor@Example.com"])
    monkeypatch.setattr(settings, "ADMIN_EMAILS", [])
    monkeypatch.setattr(settings, "OAUTH_REDIRECT_URI", "http://testserver/api/auth/callback")
    monkeypatch.setattr(settings, "SCAN_INTERVAL_MINUTES", 0)


@pytest.fixture(autouse=True)
def isolate_uploads(monkeypatch, tmp_path):
    """Images and cached narration go to a temporary folder, not backend/media_uploads."""
    from app.routers import projects
    monkeypatch.setattr(projects, "UPLOAD_DIR", tmp_path / "media_uploads")


@pytest.fixture
def as_admin(monkeypatch):
    """The default test user becomes an admin, who alone may delete shared work."""
    from app.config import settings
    monkeypatch.setattr(settings, "ADMIN_EMAILS", ["editor@example.com"])
