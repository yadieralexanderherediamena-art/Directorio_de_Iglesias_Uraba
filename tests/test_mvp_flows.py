def test_full_mvp_lifecycle_and_subscription_toggle(client):
    # 1. Login Super-Admin
    res = client.post(
        "/login",
        data={"email": "admin@test.co", "password": "AdminPass123!"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == "/admin"

    # 2. Super-Admin crea una iglesia en Turbo y su cuenta de pastor
    res = client.post(
        "/admin/churches",
        data={
            "name": "Iglesia Central de Turbo",
            "delegation_name": "Sede Centro",
            "department": "Antioquia",
            "municipality": "Turbo",
            "address": "Calle 100 # 14-20",
            "pastor_name": "Pastor Carlos Mena",
            "pastor_email": "pastor.turbo@test.co",
            "pastor_password": "PastorPass123!",
        },
        follow_redirects=False,
    )
    assert res.status_code == 303

    # 3. Verificar visibilidad en API pública con filtro por municipio
    api_res = client.get("/api/v1/churches?municipality=Turbo")
    assert api_res.status_code == 200
    churches = api_res.json()
    assert len(churches) == 1
    church_id = churches[0]["id"]
    church_slug = churches[0]["slug"]

    # 4. Login como Pastor y publicar horario + prédica válida de YouTube
    client.post("/logout")
    res = client.post(
        "/login",
        data={"email": "pastor.turbo@test.co", "password": "PastorPass123!"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == "/pastor"

    # RBAC: El pastor NO puede acceder al panel Super-Admin
    forbidden = client.get("/admin")
    assert forbidden.status_code == 403

    client.post(
        "/pastor/schedules",
        data={
            "category": "Culto",
            "day_of_week": "Domingos",
            "time_range": "9:00 AM - 11:30 AM",
            "notes": "Culto general",
        },
    )
    client.post(
        "/pastor/sermons",
        data={
            "title": "Fe en tiempos de cambio",
            "preacher": "Pastor Carlos Mena",
            "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        },
    )

    detail = client.get(f"/api/v1/churches/{church_slug}").json()
    assert len(detail["schedules"]) == 1
    assert detail["sermons"][0]["youtube_video_id"] == "dQw4w9WgXcQ"

    # 5. Super-Admin suspende suscripción -> desaparece del portal público
    client.post("/logout")
    client.post("/login", data={"email": "admin@test.co", "password": "AdminPass123!"})
    client.post(f"/admin/churches/{church_id}/toggle")

    hidden_res = client.get(f"/api/v1/churches/{church_slug}")
    assert hidden_res.status_code == 404
    assert client.get("/api/v1/churches?municipality=Turbo").json() == []


def test_pastor_self_registration_creates_hidden_church_and_logs_in(client, db_session):
    from app.models.entities import Church, User, UserRole

    # Verificar botones de Google y formularios en /login y /register
    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert "Continuar con Google" in login_page.text
    assert 'href="/auth/google"' in login_page.text

    reg_page = client.get("/register")
    assert reg_page.status_code == 200
    assert "Continuar con Google" in reg_page.text
    assert 'action="/register"' in reg_page.text

    # Registro libre de pastor por correo
    res = client.post(
        "/register",
        data={
            "church_name": "Iglesia Esperanza de Apartadó",
            "municipality": "Apartadó",
            "pastor_name": "Pastor Luis Pérez",
            "email": "luis.perez@test.co",
            "password": "Password123!",
            "password_confirm": "Password123!",
        },
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == "/pastor"

    user = db_session.query(User).filter(User.email == "luis.perez@test.co").first()
    assert user is not None
    assert user.role == UserRole.PASTOR
    assert user.auth_provider == "local"
    assert user.hashed_password is not None

    church = db_session.query(Church).filter(Church.id == user.church_id).first()
    assert church is not None
    assert church.subscription_active is False
    assert church.municipality == "Apartadó"

    # Debe quedar oculta en el directorio público
    public_res = client.get("/")
    assert public_res.status_code == 200
    assert "Iglesia Esperanza de Apartadó" not in public_res.text

    # Debe estar logueado en /pastor y bloqueado en /admin (require_super_admin)
    assert client.get("/pastor").status_code == 200
    assert client.get("/admin").status_code == 403

    # Correo duplicado retorna 400
    dup = client.post(
        "/register",
        data={
            "church_name": "Otra Iglesia",
            "municipality": "Turbo",
            "pastor_name": "Otro Pastor",
            "email": "luis.perez@test.co",
            "password": "Password123!",
            "password_confirm": "Password123!",
        },
        follow_redirects=False,
    )
    assert dup.status_code == 400

    # POST /logout sigue funcionando intacto
    logout_res = client.post("/logout", follow_redirects=False)
    assert logout_res.status_code == 303
    assert logout_res.headers["location"] == "/"
    assert client.get("/pastor").status_code == 401


def test_google_oauth_callback_creates_draft_and_reuses_existing_user(client, db_session, monkeypatch):
    from app.models.entities import Church, User, UserRole
    from app.routers import auth as auth_router

    async def fake_authorize_access_token(_request):
        return {
            "userinfo": {
                "email": "pastor.google@test.co",
                "name": "Pastor Google",
                "picture": "https://example.com/avatar.jpg",
                "email_verified": True,
            }
        }

    monkeypatch.setattr(auth_router.oauth.google, "authorize_access_token", fake_authorize_access_token)

    # 1. Primer ingreso con Google: crea usuario + iglesia en borrador
    res = client.get("/auth/google/callback", follow_redirects=False)
    assert res.status_code == 303
    assert res.headers["location"] == "/pastor"

    user = db_session.query(User).filter(User.email == "pastor.google@test.co").first()
    assert user is not None
    assert user.role == UserRole.PASTOR
    assert user.auth_provider == "google"
    assert user.hashed_password is None

    church = db_session.query(Church).filter(Church.id == user.church_id).first()
    assert church is not None
    assert church.subscription_active is False
    assert church.name == "Mi Iglesia (por configurar)"
    assert church.pastor_name == "Pastor Google"

    # Acceso autenticado a /pastor (debe marcar Nombre de la iglesia como pendiente) y bloqueado en /admin
    google_dash = client.get("/pastor")
    assert google_dash.status_code == 200
    assert "Nombre de la iglesia" in google_dash.text
    assert client.get("/admin").status_code == 403

    # 2. Cerrar sesión e intentar login con contraseña (no debe lanzar 500)
    client.post("/logout")
    bad_login = client.post(
        "/login",
        data={"email": "pastor.google@test.co", "password": "AnyPassword123!"},
        follow_redirects=False,
    )
    assert bad_login.status_code == 401
    assert "Google" in bad_login.text

    # 3. Segundo ingreso con Google: inicia sesión normalmente sin duplicar iglesia
    res2 = client.get("/auth/google/callback", follow_redirects=False)
    assert res2.status_code == 303
    assert res2.headers["location"] == "/pastor"
    assert db_session.query(Church).count() == 1
    assert client.get("/pastor").status_code == 200


def test_pastor_dashboard_completion_draft_banner_and_maps_iframe_cleanup(client, db_session):
    from app.models.entities import Church, User

    # Registrar pastor nuevo en modo borrador
    reg = client.post(
        "/register",
        data={
            "church_name": "Iglesia Monte de Sion",
            "municipality": "Carepa",
            "pastor_name": "Pastor Mateo Ríos",
            "email": "mateo.rios@test.co",
            "password": "Password123!",
            "password_confirm": "Password123!",
        },
        follow_redirects=False,
    )
    assert reg.status_code == 303

    # 1. Dashboard en borrador: muestra banner de borrador, completitud inicial y acciones rápidas
    dash = client.get("/pastor")
    assert dash.status_code == 200
    assert "modo borrador" in dash.text
    assert "Copiar enlace público" in dash.text
    assert "Ver mi página" in dash.text
    assert "14%" in dash.text
    assert "Logo de la iglesia" in dash.text
    assert "Al menos 1 horario" in dash.text

    # 2. Guardar perfil cambiando nombre y municipio + pegando un <iframe> completo de Google Maps
    iframe_code = (
        '<iframe src="https://www.google.com/maps/embed?pb=!1m18!1m12!test123" '
        'width="600" height="450" style="border:0;" allowfullscreen="" loading="lazy"></iframe>'
    )
    save_res = client.post(
        "/pastor/profile",
        data={
            "name": "Iglesia Monte de Sión Central",
            "municipality": "Apartadó",
            "address": "Calle 80 # 65-10",
            "description": "Congregación familiar en Apartadó.",
            "announcements": "",
            "maps_embed_url": iframe_code,
            "youtube_channel_url": "",
            "pastor_name": "Pastor Mateo Ríos",
            "pastor_bio": "",
            "pastor_years_ministry": "5",
            "pastor_contact": "3125550000",
            "pastor_delegations": "",
            "primary_color": "#0ea5e9",
        },
        follow_redirects=False,
    )
    assert save_res.status_code == 303

    user = db_session.query(User).filter(User.email == "mateo.rios@test.co").first()
    church = db_session.query(Church).filter(Church.id == user.church_id).first()
    db_session.refresh(church)
    assert church.name == "Iglesia Monte de Sión Central"
    assert church.municipality == "Apartadó"
    assert church.slug == "iglesia-monte-de-sion-central-apartado"
    assert church.maps_embed_url == "https://www.google.com/maps/embed?pb=!1m18!1m12!test123"

    # 3. Agregar 1 horario y un logo -> debe llegar al 100% de completitud
    client.post(
        "/pastor/schedules",
        data={
            "category": "Culto",
            "day_of_week": "Domingo",
            "time_range": "9:00 AM - 11:30 AM",
            "notes": "Culto dominical",
        },
        follow_redirects=False,
    )
    church.logo_url = "/static/uploads/test-logo.png"
    db_session.commit()

    dash_complete = client.get("/pastor")
    assert dash_complete.status_code == 200
    assert "100%" in dash_complete.text
    assert "Perfil completo" in dash_complete.text