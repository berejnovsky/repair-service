from fastapi import FastAPI, Depends, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import update, select
from .database import SessionLocal, engine
from .models import Base, User, Request as RepairRequest, Role, RequestStatus

Base.metadata.create_all(bind=engine)

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key="dev_secret")

templates = Jinja2Templates(directory="app/templates")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(request: Request, db: Session) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.get(User, int(user_id))


def require_role(request: Request, db: Session, role: Role) -> User:
    u = get_current_user(request, db)
    if not u:
        raise PermissionError("not auth")
    if u.role != role:
        raise PermissionError("forbidden")
    return u


def ensure_seed(db: Session) -> None:
    exists = db.execute(select(User.id).limit(1)).first()
    if exists:
        return

    db.add_all([
        User(name="dispatcher", role=Role.dispatcher),
        User(name="master1", role=Role.master),
        User(name="master2", role=Role.master),
    ])
    db.commit()

    m1 = db.execute(select(User).where(User.name == "master1")).scalar_one()
    m2 = db.execute(select(User).where(User.name == "master2")).scalar_one()

    db.add_all([
        RepairRequest(client_name="Анна", phone="1", address="A", problem_text="P", status=RequestStatus.new),
        RepairRequest(client_name="Павел", phone="1", address="A", problem_text="P", status=RequestStatus.new),
        RepairRequest(client_name="Олег", phone="1", address="A", problem_text="P", status=RequestStatus.new),
        RepairRequest(client_name="Мария", phone="1", address="A", problem_text="P", status=RequestStatus.assigned, assigned_to=m1.id),
        RepairRequest(client_name="Елена", phone="1", address="A", problem_text="P", status=RequestStatus.assigned, assigned_to=m1.id),
        RepairRequest(client_name="Никита", phone="1", address="A", problem_text="P", status=RequestStatus.in_progress, assigned_to=m2.id),
    ])
    db.commit()


@app.on_event("startup")
def startup_seed():
    db = SessionLocal()
    try:
        ensure_seed(db)
    finally:
        db.close()


@app.get("/", response_class=HTMLResponse)
def create_page(request: Request):
    return templates.TemplateResponse("create.html", {"request": request})


@app.post("/requests")
def create_request(
    request: Request,
    client_name: str = Form(...),
    phone: str = Form(...),
    address: str = Form(...),
    problem_text: str = Form(...),
    db: Session = Depends(get_db),
):
    r = RepairRequest(
        client_name=client_name,
        phone=phone,
        address=address,
        problem_text=problem_text,
        status=RequestStatus.new,
    )
    db.add(r)
    db.commit()
    return RedirectResponse("/", status_code=302)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    users = db.execute(select(User).order_by(User.name.asc())).scalars().all()
    return templates.TemplateResponse("login_select.html", {"request": request, "users": users})


@app.post("/login")
def login(user_id: int = Form(...), request: Request = None, db: Session = Depends(get_db)):
    user = db.get(User, int(user_id))
    if not user:
        return PlainTextResponse("bad user", status_code=401)

    request.session["user_id"] = user.id

    if user.role == Role.dispatcher:
        return RedirectResponse("/dispatcher", status_code=302)
    return RedirectResponse("/master", status_code=302)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@app.get("/dispatcher", response_class=HTMLResponse)
def dispatcher_page(request: Request, status: str = "", db: Session = Depends(get_db)):
    try:
        require_role(request, db, Role.dispatcher)
    except PermissionError:
        return RedirectResponse("/login", status_code=302)

    q = select(RepairRequest).order_by(RepairRequest.created_at.desc())
    if status:
        q = q.where(RepairRequest.status == RequestStatus(status))

    reqs = db.execute(q).scalars().all()
    masters = db.execute(select(User).where(User.role == Role.master).order_by(User.name.asc())).scalars().all()

    master_by_id = {m.id: m.name for m in masters}
    view_rows = []
    for r in reqs:
        view_rows.append({
            "id": r.id,
            "client_name": r.client_name,
            "phone": r.phone,
            "address": r.address,
            "problem_text": r.problem_text,
            "status": r.status.value,
            "master_name": master_by_id.get(r.assigned_to),
        })

    return templates.TemplateResponse(
        "dispatcher.html",
        {"request": request, "requests": view_rows, "masters": masters},
    )


@app.post("/dispatcher/{request_id}/assign")
def dispatcher_assign(
    request: Request,
    request_id: int,
    master_id: int = Form(...),
    db: Session = Depends(get_db),
):
    try:
        require_role(request, db, Role.dispatcher)
    except PermissionError:
        return RedirectResponse("/login", status_code=302)

    db.execute(
        update(RepairRequest)
        .where(RepairRequest.id == request_id)
        .values(status=RequestStatus.assigned, assigned_to=int(master_id))
    )
    db.commit()
    return RedirectResponse("/dispatcher", status_code=302)


@app.post("/dispatcher/{request_id}/cancel")
def dispatcher_cancel(request: Request, request_id: int, db: Session = Depends(get_db)):
    try:
        require_role(request, db, Role.dispatcher)
    except PermissionError:
        return RedirectResponse("/login", status_code=302)

    db.execute(
        update(RepairRequest)
        .where(RepairRequest.id == request_id)
        .values(status=RequestStatus.canceled)
    )
    db.commit()
    return RedirectResponse("/dispatcher", status_code=302)


@app.get("/master", response_class=HTMLResponse)
def master_page(request: Request, db: Session = Depends(get_db)):
    try:
        u = require_role(request, db, Role.master)
    except PermissionError:
        return RedirectResponse("/login", status_code=302)

    reqs = db.execute(
        select(RepairRequest)
        .where(
            RepairRequest.assigned_to == u.id,
            RepairRequest.status.in_([RequestStatus.assigned, RequestStatus.in_progress]),
        )
        .order_by(RepairRequest.updated_at.desc())
    ).scalars().all()

    view_rows = []
    for r in reqs:
        view_rows.append({
            "id": r.id,
            "client_name": r.client_name,
            "address": r.address,
            "problem_text": r.problem_text,
            "status": r.status.value,
        })

    return templates.TemplateResponse("master.html", {"request": request, "requests": view_rows})


@app.post("/master/{request_id}/take")
def master_take(request: Request, request_id: int, db: Session = Depends(get_db)):
    try:
        u = require_role(request, db, Role.master)
    except PermissionError:
        return RedirectResponse("/login", status_code=302)

    result = db.execute(
        update(RepairRequest)
        .where(
            RepairRequest.id == request_id,
            RepairRequest.assigned_to == u.id,
            RepairRequest.status == RequestStatus.assigned,
        )
        .values(status=RequestStatus.in_progress)
    )
    db.commit()

    if result.rowcount == 1:
        return RedirectResponse("/master", status_code=302)

    return PlainTextResponse("already taken", status_code=409)


@app.post("/master/{request_id}/done")
def master_done(request: Request, request_id: int, db: Session = Depends(get_db)):
    try:
        u = require_role(request, db, Role.master)
    except PermissionError:
        return RedirectResponse("/login", status_code=302)

    result = db.execute(
        update(RepairRequest)
        .where(
            RepairRequest.id == request_id,
            RepairRequest.assigned_to == u.id,
            RepairRequest.status == RequestStatus.in_progress,
        )
        .values(status=RequestStatus.done)
    )
    db.commit()

    if result.rowcount == 1:
        return RedirectResponse("/master", status_code=302)

    return PlainTextResponse("cannot done", status_code=409)