from app import app

def test_health():
    client = app.test_client()
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "fine"

def test_home_returns_version():
    client = app.test_client()
    response = client.get("/")
    assert "version" in response.get_json()