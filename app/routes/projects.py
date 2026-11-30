import csv
import io
import urllib
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from app.database import get_db
from app.dependencies import (
    CsrfProtect,
    get_csrf_pair,
    get_project_with_access,
    get_project_with_access_with_admin,
    require_user,
    validate_csrf_token,
)
from app.forms.delete import DeleteForm
from app.forms.member import MemberForm
from app.forms.project import ProjectForm
from app.forms.tasks import TaskForm
from app.models import Priority, Project, Status, User
from app.services import admin_services as admin_service
from app.services import permission_services as permission_service
from app.services import project_services as project_service
from app.services import search_services as search_service
from app.services import task_services as task_service
from app.services.activity_services import log_activity
from app.templates.templates import templates

router = APIRouter(prefix="/projects", tags=["projects"])

TASKS_PER_PAGE = 10


@router.get("")
def get_projects(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    csrf_token, signed_token = csrf_pair
    projects = project_service.get_all_projects(db, user)
    flash_message = request.session.pop("flash_message", None)
    flash_type = request.session.pop("flash_type", "success")

    response = templates.TemplateResponse(
        request,
        "projects/list.html",
        {
            "user": user,
            "projects": projects,
            "flash_message": flash_message,
            "flash_type": flash_type,
            "csrf_token": csrf_token,
        },
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@router.get("/create")
def create_project_page(
    request: Request,
    user: User = Depends(require_user),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    csrf_token, signed_token = csrf_pair
    response = templates.TemplateResponse(
        request,
        "projects/create.html",
        {"user": user, "field_errors": None, "csrf_token": csrf_token},
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@router.post("/create")
def create_project(
    request: Request,
    user: User = Depends(require_user),
    name: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    _: None = Depends(validate_csrf_token),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    try:
        form = ProjectForm(name=name, description=description)
    except ValidationError as e:
        field_errors = {}
        for error in e.errors():
            field = error["loc"][0]
            message = error["msg"]
            field_errors.setdefault(field, []).append(message)
        csrf_token, signed_token = csrf_pair
        response = templates.TemplateResponse(
            request,
            "projects/create.html",
            {
                "user": user,
                "field_errors": field_errors,
                "name": name,
                "description": description,
                "csrf_token": csrf_token,
            },
        )
        csrf_protect.set_csrf_cookie(signed_token, response)
        return response
    project = project_service.create_project(db, form, user)
    response = RedirectResponse("/projects", status_code=303)
    p_m = MemberForm(member_id=user.id, role="Владелец")
    project_service.add_member(db, project, p_m)
    log_activity(
        db,
        project.id,
        user.id,
        "created",
        "project",
        project.id,
        f"Проект «{project.name}» был создан",
    )
    request.session["flash_message"] = "Проект успешно создан"
    request.session["flash_type"] = "success"
    return response


@router.get("/{p_id}")
def get_project_by_id(
    request: Request,
    p_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    project: Project = Depends(get_project_with_access_with_admin),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    csrf_token, signed_token = csrf_pair
    all_users = admin_service.get_all_users(db)
    available_users = project_service.get_available_users(db, p_id, all_users)
    tasks, task_count, _ = project_service.get_project_tasks(db, p_id, "", "", "", "", "", "", 1, 0)
    flash_message = request.session.pop("flash_message", None)
    flash_type = request.session.pop("flash_type", "success")

    activities = project_service.get_activities(db, project)
    response = templates.TemplateResponse(
        request,
        "projects/detail.html",
        {
            "user": user,
            "tasks": tasks,
            "project": project,
            "members": admin_service.get_all_users(db),
            "available_users": available_users,
            "flash_type": flash_type,
            "flash_message": flash_message,
            "activities": activities,
            "csrf_token": csrf_token,
            "removable_members": project.members,
        },
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@router.get("/{p_id}/edit")
def edit_project_page(
    p_id: int,
    request: Request,
    user: User = Depends(require_user),
    project: Project = Depends(get_project_with_access),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    csrf_token, signed_token = csrf_pair
    if not permission_service.can_edit_project(user, project):
        raise HTTPException(status_code=403, detail="Нет прав")
    response = templates.TemplateResponse(
        request,
        "projects/edit.html",
        {"user": user, "field_errors": None, "project": project, "csrf_token": csrf_token},
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@router.post("/{p_id}/edit")
def edit_project(
    request: Request,
    p_id: int,
    user: User = Depends(require_user),
    name: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    project: Project = Depends(get_project_with_access),
    _: None = Depends(validate_csrf_token),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    if not permission_service.can_edit_project(user, project):
        raise HTTPException(status_code=403, detail="Нет прав")
    try:
        form = ProjectForm(name=name, description=description)
    except ValidationError as e:
        field_errors = {}
        for error in e.errors():
            field = error["loc"][0]
            message = error["msg"]
            field_errors.setdefault(field, []).append(message)
        csrf_token, signed_token = csrf_pair
        response = templates.TemplateResponse(
            request,
            "projects/edit.html",
            {
                "project": project,
                "user": user,
                "name": name,
                "description": description,
                "field_errors": field_errors,
                "csrf_token": csrf_token,
            },
        )
        csrf_protect.set_csrf_cookie(signed_token, response)
        return response
    project_service.edit_project(db, project, form)
    log_activity(
        db,
        project.id,
        user.id,
        "updated",
        "project",
        project.id,
        f"Проект был изменён. Имя: «{project.name}», Описание: {project.description}",
    )
    request.session["flash_message"] = "Проект успешно изменён"
    request.session["flash_type"] = "success"

    response = RedirectResponse(f"/projects/{p_id}", status_code=303)
    return response


@router.post("/{p_id}/delete")
def delete_project(
    request: Request,
    p_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
    project: Project = Depends(get_project_with_access),
    _: None = Depends(validate_csrf_token),
):
    if not permission_service.can_delete_project(user, project):
        raise HTTPException(status_code=403, detail="Нет прав")
    project_service.delete_project(db, project)
    request.session["flash_message"] = "Проект успешно удалён"
    request.session["flash_type"] = "success"
    response = RedirectResponse("/projects", status_code=303)
    return response


@router.post("/{p_id}/members")
def manage_member(
    request: Request,
    p_id: int,
    user_search: str = Form(""),
    user_search_delete: str = Form(""),
    role: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    action: str = Form(""),
    project: Project = Depends(get_project_with_access),
    _: None = Depends(validate_csrf_token),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    if not permission_service.can_edit_project(user, project):
        raise HTTPException(status_code=403, detail="Нет прав")
    activities = project_service.get_activities(db, project)
    if action == "add":
        target_user = search_service.search_user_by_username_or_email(db, user_search)
        if not target_user:
            field_errors = {"user_search": "Пользователь не найден. Проверьте username или email."}
            flash_type = "warning"
            flask_message = f"Пользователь {user_search} не найден. Проверьте username или email."
            csrf_token, signed_token = csrf_pair
            response = templates.TemplateResponse(
                request,
                "projects/detail.html",
                {
                    "user": user,
                    "project": project,
                    "members": project_service.get_project_members(db, project),
                    "available_users": project_service.get_available_users(
                        db, p_id, admin_service.get_all_users(db)
                    ),
                    "field_errors": field_errors,
                    "user_search": user_search,
                    "user_search_delete": None,
                    "role": role,
                    "activities": activities,
                    "removable_members": project.members,
                    "csrf_token": csrf_token,
                    "flash_message": flask_message,
                    "flash_type": flash_type,
                },
                status_code=400,
            )
            csrf_protect.set_csrf_cookie(signed_token, response)
            return response
        form = MemberForm(member_id=target_user.id, role=role)
        if project_service.add_member(db, project, form):
            log_activity(
                db,
                project.id,
                user.id,
                "member_added",
                "user",
                target_user.id,
                f"Пользователь {target_user.display_name} добавлен в проект",
            )
            request.session["flash_message"] = "Пользователь успешно добавлен в проект"
            request.session["flash_type"] = "success"
        else:
            field_errors = {"user_search": f"Пользователь {user_search} уже состоит в проекте"}
            flash_type = "warning"
            flask_message = f"Пользователь {user_search} уже состоит в проекте"
            csrf_token, signed_token = csrf_pair
            response = templates.TemplateResponse(
                request,
                "projects/detail.html",
                {
                    "user": user,
                    "project": project,
                    "members": project_service.get_project_members(db, project),
                    "available_users": project_service.get_available_users(
                        db, p_id, admin_service.get_all_users(db)
                    ),
                    "field_errors": field_errors,
                    "removable_members": project.members,
                    "activities": activities,
                    "user_search": user_search,
                    "user_search_delete": None,
                    "role": role,
                    "csrf_token": csrf_token,
                    "flash_message": flask_message,
                    "flash_type": flash_type,
                },
                status_code=400,
            )
            csrf_protect.set_csrf_cookie(signed_token, response)
            return response
    elif action == "remove":
        removable_members = project.members
        if len(removable_members) <= 1:
            flash_type = "warning"
            flask_message = "Нельзя удалить пользователя, если он единственный"
            csrf_token, signed_token = csrf_pair
            response = templates.TemplateResponse(
                request,
                "projects/detail.html",
                {
                    "user": user,
                    "project": project,
                    "members": project_service.get_project_members(db, project),
                    "available_users": project_service.get_available_users(
                        db, p_id, admin_service.get_all_users(db)
                    ),
                    "field_errors": None,
                    "user_search": None,
                    "user_search_delete": user_search_delete,
                    "activities": activities,
                    "role": role,
                    "removable_members": removable_members,
                    "csrf_token": csrf_token,
                    "flash_message": flask_message,
                    "flash_type": flash_type,
                },
                status_code=400,
            )
            csrf_protect.set_csrf_cookie(signed_token, response)
            return response
        target_user = search_service.search_user_by_username_or_email(db, user_search_delete)
        if not target_user:
            field_errors = {
                "user_search_delete": "Пользователь не найден. Проверьте username или email."
            }
            flash_type = "warning"
            flask_message = (
                f"Пользователь {user_search_delete} не найден. Проверьте username или email."
            )
            csrf_token, signed_token = csrf_pair
            response = templates.TemplateResponse(
                request,
                "projects/detail.html",
                {
                    "user": user,
                    "project": project,
                    "members": project_service.get_project_members(db, project),
                    "available_users": project_service.get_available_users(
                        db, p_id, admin_service.get_all_users(db)
                    ),
                    "field_errors": field_errors,
                    "user_search": None,
                    "user_search_delete": user_search_delete,
                    "activities": activities,
                    "role": role,
                    "removable_members": project.members,
                    "csrf_token": csrf_token,
                    "flash_message": flask_message,
                    "flash_type": flash_type,
                },
                status_code=400,
            )
            csrf_protect.set_csrf_cookie(signed_token, response)
            return response
        form = DeleteForm(member_id=target_user.id, project_id=project.id)
        if project_service.delete_member(db, form):
            log_activity(
                db,
                project.id,
                user.id,
                "member_deleted",
                "user",
                target_user.id,
                f"Пользователь {target_user.display_name} удалён из проекта",
            )
            request.session["flash_message"] = "Пользователь успешно удалён из проекта"
            request.session["flash_type"] = "success"
        else:
            field_errors = {
                "user_search_delete": f"Пользователь {user_search_delete} не состоит в проекте"
            }
            flash_type = "warning"
            flask_message = f"Пользователь {user_search_delete} не состоит в проекте"
            csrf_token, signed_token = csrf_pair
            response = templates.TemplateResponse(
                request,
                "projects/detail.html",
                {
                    "user": user,
                    "project": project,
                    "members": project_service.get_project_members(db, project),
                    "available_users": project_service.get_available_users(
                        db, p_id, admin_service.get_all_users(db)
                    ),
                    "field_errors": field_errors,
                    "user_search": None,
                    "removable_members": project.members,
                    "user_search_delete": user_search_delete,
                    "activities": activities,
                    "role": role,
                    "csrf_token": csrf_token,
                    "flash_message": flask_message,
                    "flash_type": flash_type,
                },
                status_code=400,
            )
            csrf_protect.set_csrf_cookie(signed_token, response)
            return response
    response = RedirectResponse(f"/projects/{p_id}", status_code=303)
    return response


@router.get("/{p_id}/tasks")
def get_project_tasks(
    request: Request,
    p_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    project: Project = Depends(get_project_with_access_with_admin),
    status: str = Query(""),
    priority: str = Query(""),
    sort_by: str = Query("created_at"),
    filter_member: str = Query(""),
    sort_order: str = Query("desc"),
    search: str = Query(""),
    page: int = Query(1, ge=1),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    if sort_by not in ("created_at", "due_date", "priority", "title"):
        return RedirectResponse(
            request.url.include_query_params(sort_by="created_at"),
            status_code=303,
        )
    csrf_token, signed_token = csrf_pair
    flash_message = request.session.pop("flash_message", None)
    flash_type = request.session.pop("flash_type", "success")
    filters = {
        "status": status,
        "priority": priority,
        "filter_member": filter_member,
        "sort_by": sort_by,
        "sort_order": sort_order,
        "search": search,
    }
    request.session[f"filters_{p_id}"] = filters
    tasks, total_count, total_pages = project_service.get_project_tasks(
        db, p_id, status, priority, filter_member, sort_order, sort_by, search, page, TASKS_PER_PAGE
    )
    tasks_by_status = {
        "Новая": [],
        "В работе": [],
        "Выполнена": [],
    }

    for task in tasks:
        status_name = task.status.value
        if status_name in tasks_by_status:
            tasks_by_status[status_name].append(task)
    response = templates.TemplateResponse(
        request,
        "projects/project_tasks.html",
        {
            "user": user,
            "today": date.today(),
            "tasks": tasks,
            "project": project,
            "status": status,
            "priority": priority,
            "filter_member": filter_member,
            "search": search,
            "total_count": total_count,
            "priorities": Priority,
            "statuses": Status,
            "tasks_by_status": tasks_by_status,
            "flash_message": flash_message,
            "flash_type": flash_type,
            "csrf_token": csrf_token,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "tasks_per_page": TASKS_PER_PAGE,
            "total_pages": total_pages,
            "page": page,
        },
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@router.get("/{p_id}/tasks/create")
def create_task_page(
    request: Request,
    p_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    project: Project = Depends(get_project_with_access),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    csrf_token, signed_token = csrf_pair
    response = templates.TemplateResponse(
        request,
        "tasks/create.html",
        {
            "user": user,
            "project": project,
            "field_errors": None,
            "members": project_service.get_project_members(db, project),
            "statuses": Status,
            "priorities": Priority,
            "csrf_token": csrf_token,
        },
    )
    csrf_protect.set_csrf_cookie(signed_token, response)
    return response


@router.post("/{p_id}/tasks/create")
def create_task(
    request: Request,
    p_id: int,
    title: str = Form(""),
    description: str = Form(""),
    priority: Priority = Form(default=Priority.MEDIUM),
    assignee_id: str = Form(""),
    due_date: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
    project: Project = Depends(get_project_with_access),
    _: None = Depends(validate_csrf_token),
    csrf_protect: CsrfProtect = Depends(),
    csrf_pair: tuple = Depends(get_csrf_pair),
):
    assignee_id = int(assignee_id) if assignee_id else None
    if due_date != "" and not task_service.is_valid_date(due_date, "%Y-%m-%d"):
        field_errors = {"due_date": ("Невалидный формат даты",)}
        csrf_token, signed_token = csrf_pair
        response = templates.TemplateResponse(
            request,
            "tasks/create.html",
            {
                "user": user,
                "project": project,
                "field_errors": field_errors,
                "title": title,
                "description": description,
                "due_date": due_date,
                "priority": priority,
                "assignee_id": assignee_id,
                "members": project_service.get_project_members(db, project),
                "priorities": Priority,
                "csrf_token": csrf_token,
            },
        )
        csrf_protect.set_csrf_cookie(signed_token, response)
        return response
    due_date = date.fromisoformat(due_date) if due_date else None
    if project is None:
        raise HTTPException(404, "Проект не найден")
    try:
        form = TaskForm(
            title=title,
            description=description,
            priority=priority,
            assignee_id=assignee_id,
            due_date=due_date,
        )
    except ValidationError as e:
        fields_errors = {}
        for error in e.errors():
            field = error["loc"][0]
            message = error["msg"]
            fields_errors.setdefault(field, []).append(message)
        csrf_token, signed_token = csrf_pair
        response = templates.TemplateResponse(
            request,
            "tasks/create.html",
            {
                "user": user,
                "project": project,
                "field_errors": fields_errors,
                "title": title,
                "description": description,
                "due_date": due_date,
                "priority": priority,
                "assignee_id": assignee_id,
                "members": project_service.get_project_members(db, project),
                "priorities": Priority,
                "csrf_token": csrf_token,
            },
            status_code=400,
        )
        csrf_protect.set_csrf_cookie(signed_token, response)
        return response
    task = task_service.create_task(db, user, p_id, form)
    assignee_name = "Нет"
    if db.get(User, assignee_id):
        assignee_name = db.get(User, assignee_id).display_name
    log_activity(
        db,
        p_id,
        user.id,
        "created",
        "task",
        task.id,
        f"создал задачу «{task.title}». Название: {title}, Приоритет: {priority},"
        f" Назначенный: {assignee_name}, Выполнить до: {due_date}",
    )
    request.session["flash_message"] = "Задача успешно создана"
    request.session["flash_type"] = "success"
    response = RedirectResponse(f"/projects/{p_id}", status_code=303)
    return response


@router.get("/{p_id}/tasks/export")
def export_tasks_csv(
    p_id: int,
    request: Request,
    status: str = Query(""),
    priority: str = Query(""),
    filter_member: str = Query(""),
    sort_by: str = Query("created_at"),
    sort_order: str = Query("desc"),
    search: str = Query(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    project: Project = Depends(get_project_with_access),
):
    if not project:
        raise HTTPException(404, "Проект не найден")

    tasks, task_count, _ = project_service.get_project_tasks(
        db, p_id, status, priority, filter_member, sort_order, sort_by, search, 1, 0
    )

    # Генерируем CSV
    output = io.StringIO()
    # UTF-8 BOM для корректного открытия в Excel
    output.write("\ufeff")

    writer = csv.writer(output, quoting=csv.QUOTE_ALL)

    # Заголовки
    writer.writerow(
        [
            "ID",
            "Название",
            "Описание",
            "Статус",
            "Приоритет",
            "Исполнитель",
            "Создатель",
            "Дата создания",
            "Срок выполнения",
            "Дата обновления",
        ]
    )

    for task in tasks:
        writer.writerow(
            [
                task.id,
                task.title,
                task.description or "",
                task.status.value if hasattr(task.status, "value") else str(task.status),
                task.priority.value if hasattr(task.priority, "value") else str(task.priority),
                task.assignee.username if task.assignee else "",
                task.user.username if task.user else "",
                task.created_at.strftime("%d.%m.%Y %H:%M") if task.created_at else "",
                task.due_date.strftime("%d.%m.%Y") if task.due_date else "",
                task.updated_at.strftime("%d.%m.%Y %H:%M") if task.updated_at else "",
            ]
        )

    date_str = datetime.now().strftime("%Y%m%d_%H%M")

    safe_name = "".join(c for c in project.name if c.isalnum() or c in (" ", "_", "-")).strip()
    raw_filename = f"tasks_{safe_name}_{date_str}.csv"

    encoded_filename = urllib.parse.quote(raw_filename)

    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"},
    )
