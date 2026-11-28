from fastapi import Depends, HTTPException, Request
from fastapi_csrf_protect import CsrfProtect
from fastapi_csrf_protect.exceptions import CsrfProtectError
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.requests import Request as StarletteRequest
from starlette.responses import RedirectResponse

from app.config import settings
from app.database import get_db
from app.forms import project
from app.models import Comment, Project, Task, User


class AuthRequiredException(HTTPException):
    def __init__(self, next_page: str = ""):
        super().__init__(
            status_code=401,
            detail="Требуется авторизация",
        )
        self.next_page = next_page


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.get(User, user_id)


def require_user(
    request: Request, user: User | None = Depends(get_current_user)
) -> User | RedirectResponse:
    if user is None:
        next_page = request.url.path
        if request.url.query:
            next_page += f"?{request.url.query}"

        raise AuthRequiredException(next_page=next_page)

    if user.is_banned:
        request.session.clear()
        raise HTTPException(403, "Ваш аккаунт заблокирован")
    return user


def require_project_member(user: User | None = Depends(require_user)) -> User:
    if user not in project.member:
        raise HTTPException(status_code=403)
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Доступ запрещён. Требуются права администратора.")
    return user


def get_project_with_access(
    p_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Project:
    project = db.get(Project, p_id)

    if project is None:
        raise HTTPException(404, "Проект не найден")

    if user not in project.members:
        raise HTTPException(403, "Проект не найден или у вас нет доступа")

    return project


def get_project_with_access_with_admin(
    p_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Project:
    project = db.get(Project, p_id)

    if project is None:
        raise HTTPException(404, "Проект не найден")

    if user not in project.members and not user.is_admin:
        raise HTTPException(403, "Проект не найден или у вас нет доступа")

    return project


def get_task_with_access_with_admin(
    t_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Task:
    task = db.get(Task, t_id)

    if task is None:
        raise HTTPException(404, "Проект не найден")

    if user not in task.project.members and not user.is_admin:
        raise HTTPException(403, "Задача не найдена или у вас нет доступа")

    return task


def get_task_with_access(
    t_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Task:
    task = db.get(Task, t_id)

    if task is None:
        raise HTTPException(404, "Проект не найден")

    if user not in task.project.members:
        raise HTTPException(403, "Задача не найдена или у вас нет доступа")

    return task


def delete_comment_with_access(
    c_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Comment:
    comment = db.get(Comment, c_id)

    if comment is None:
        raise HTTPException(404, "Комментарий не найден")

    if user != comment.user and not user.is_admin:
        raise HTTPException(403, "Задача не найдена или у вас нет доступа")

    return comment


class CsrfSettings(BaseModel):
    secret_key: str = settings.secret_key
    cookie_samesite: str = "lax"
    cookie_key: str = "csrf_token"
    header_name: str = "X-CSRF-Token"
    token_location: str = "header"


@CsrfProtect.load_config
def get_csrf_config():
    return CsrfSettings()


def get_csrf_pair(request: Request, csrf_protect: CsrfProtect = Depends()):
    raw = request.session.get("csrf_raw")
    signed = request.session.get("csrf_signed")
    if not raw or not signed or "csrf_token" not in request.cookies:
        raw, signed = csrf_protect.generate_csrf_tokens()
        request.session["csrf_raw"] = raw
        request.session["csrf_signed"] = signed
    return raw, signed


async def validate_csrf_token(request: Request, csrf_protect: CsrfProtect = Depends()):
    form = await request.form()
    csrf_token = form.get("csrf_token")

    if not csrf_token:
        raise HTTPException(status_code=403, detail="CSRF token missing in form")

    scope = dict(request.scope)

    scope["headers"] = [(k, v) for k, v in scope["headers"] if k.lower() != b"x-csrf-token"]

    scope["headers"].append((b"x-csrf-token", str(csrf_token).encode()))

    fake_request = StarletteRequest(scope, request.receive)

    try:
        await csrf_protect.validate_csrf(fake_request)
    except CsrfProtectError as e:
        raise HTTPException(status_code=403, detail="CSRF validation failed") from e
