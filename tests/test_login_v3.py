from login import create_app


class Fake:
    def login_url(self):
        return "https://kite.example/connect"

    def generate_session(self, token, api_secret):
        assert token == "REQUEST_SECRET"
        return {"access_token": "ACCESS_SECRET"}

    def set_access_token(self, value):
        assert value == "ACCESS_SECRET"

    def profile(self):
        return {"user_name": "Personal Name"}


def test_local_login_nonce_profile_and_no_token_output(tmp_path):
    path = tmp_path / ".access_token"
    app = create_app(Fake(), "API_SECRET", path)
    client = app.test_client()
    assert client.get("/?request_token=REQUEST_SECRET&status=success").status_code == 400
    assert client.get("/login").status_code == 302
    response = client.get("/?request_token=REQUEST_SECRET&status=success")
    assert response.status_code == 200 and path.read_text() == "ACCESS_SECRET"
    assert b"ACCESS_SECRET" not in response.data and b"Personal Name" not in response.data
    assert client.get("/?request_token=REQUEST_SECRET&status=success").status_code == 400
    assert client.get("/login", environ_overrides={"REMOTE_ADDR": "10.0.0.2"}).status_code == 403


def test_failed_profile_never_overwrites_saved_token(tmp_path):
    class Invalid(Fake):
        def profile(self):
            raise RuntimeError("PRIVATE SECRET")

    path = tmp_path / ".access_token"
    path.write_text("OLD_LOCAL_TOKEN")
    client = create_app(Invalid(), "API_SECRET", path).test_client()
    client.get("/login")
    response = client.get("/?request_token=REQUEST_SECRET&status=success")
    assert response.status_code == 400 and b"PRIVATE SECRET" not in response.data
    assert path.read_text() == "OLD_LOCAL_TOKEN"
