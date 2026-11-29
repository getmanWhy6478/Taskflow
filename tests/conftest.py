import random
import string

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.dependencies import validate_csrf_token
from app.main import app
from app.models import Priority, Project, Status, Task
from app.models.users import User
from app.services.auth_services import hash_password
from app.templates.templates import templates

TEST_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=engine)

Base.engine = engine
Base.SessionLocal = TestingSessionLocal


async def mock_validate_csrf():
    pass


@pytest.fixture(autouse=True)
def setup_database():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def db_session():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[validate_csrf_token] = mock_validate_csrf

    with TestClient(app) as test_client:
        _original_post = test_client.post

        def _get_csrf_token():
            token = test_client.cookies.get("csrf_token")
            if not token:
                test_client.get("/")
                token = test_client.cookies.get("csrf_token")
            return token

        def _add_csrf(kwargs):
            csrf_token = _get_csrf_token()
            if csrf_token:
                if "data" in kwargs and isinstance(kwargs["data"], dict):
                    kwargs["data"]["csrf_token"] = csrf_token
                elif "data" not in kwargs:
                    kwargs["data"] = {"csrf_token": csrf_token}
            return kwargs

        def patched_post(*args, **kwargs):
            kwargs = _add_csrf(kwargs)
            return _original_post(*args, **kwargs)

        test_client.post = patched_post

        yield test_client

    app.dependency_overrides.clear()


def generate_random_string(length):
    characters = string.ascii_letters + string.digits
    return "".join(random.choices(characters, k=length))


@pytest.fixture
def create_user(db_session: Session):
    def _create_user(
        username: str,
        password: str = "testpass123",
        is_admin: bool = False,
        is_banned: bool = False,
    ):
        unique_email = f"{username}_{random.randint(1000, 9999)}@test.com"
        user = User(
            username=username,
            email=unique_email,
            display_name=generate_random_string(27),
            password_hash=hash_password(password),
            is_admin=is_admin,
            is_banned=is_banned,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return _create_user


@pytest.fixture
def create_project(db_session: Session):
    def _create_project(name: str, owner_id: int):
        project = Project(name=name, owner_id=owner_id, description="Test project")
        db_session.add(project)
        db_session.commit()
        db_session.refresh(project)
        return project

    return _create_project


@pytest.fixture
def create_task(db_session: Session):
    def _create_task(
        title: str,
        project_id: int,
        author_id: int,
        description: str = "Test task",
        priority: str = Priority.MEDIUM.value,
        status: str = Status.NEW.value,
    ):
        task = Task(
            title=title,
            description=description,
            project_id=project_id,
            author_id=author_id,
            priority=priority,
            status=status,
        )
        db_session.add(task)
        db_session.commit()
        db_session.refresh(task)
        return task

    return _create_task


@pytest.fixture
def template_context(monkeypatch):
    captured = {}
    original = templates.TemplateResponse

    def wrapper(*args, **kwargs):
        response = original(*args, **kwargs)
        captured.clear()
        captured.update(response.context)
        return response

    monkeypatch.setattr(templates, "TemplateResponse", wrapper)
    return captured
