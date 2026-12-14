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