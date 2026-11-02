"""The API answers the page this app serves and this machine, nothing else."""

import os
import time

import pytest
from flask import Blueprint, Flask, jsonify, render_template_string
from werkzeug.middleware.proxy_fix import ProxyFix

from backend.api_guard import EXPIRED_HEADER, HEADER, MAX_AGE, instance_secret, protect_api

OUTSIDE = {"REMOTE_ADDR": "203.0.113.7"}


@pytest.fixture
def app(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path/"instance"))
    api = Blueprint("stations", __name__)

    @api.get("/coverage")
    def coverage():
        return jsonify(regions=[])

    app.register_blueprint(api, url_prefix="/stations")
    token = protect_api(app, {"stations"}, {"healthz"})

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok")

    @app.get("/")
    def index():
        return render_template_string('<meta name="epiot-api-token" content="{{ token }}">', token=token())

    app.token = token
    return app


def test_outside_requests_need_the_page_token(app):
    client = app.test_client()
    refused = client.get("/stations/coverage", environ_base=OUTSIDE)
    assert refused.status_code == 403 and refused.json["error"]
    assert client.get("/stations/coverage", environ_base=OUTSIDE, headers={HEADER: "forged"}).status_code == 403
    page = client.get("/", environ_base=OUTSIDE).get_data(as_text=True)
    token = page.split('content="')[1].split('"')[0]
    allowed = client.get("/stations/coverage", environ_base=OUTSIDE, headers={HEADER: token, "Sec-Fetch-Site": "same-origin"})
    assert allowed.status_code == 200


def test_cross_site_browser_requests_are_refused_even_with_a_token(app):
    response = app.test_client().get("/stations/coverage", environ_base=OUTSIDE,
                                     headers={HEADER: app.token(), "Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


def test_expired_tokens_are_marked_so_the_page_can_renew(app, monkeypatch):
    token = app.token()
    monkeypatch.setattr(time, "time", lambda: 10**10)
    response = app.test_client().get("/stations/coverage", environ_base=OUTSIDE, headers={HEADER: token})
    assert response.status_code == 403 and response.headers[EXPIRED_HEADER] == "1"
    assert MAX_AGE <= 7*24*3600


def test_this_machine_and_other_routes_are_not_restricted(app):
    client = app.test_client()
    assert client.get("/stations/coverage").status_code == 200   # test client is 127.0.0.1
    assert client.get("/healthz", environ_base={"REMOTE_ADDR": "::1"}).status_code == 200
    assert client.get("/healthz", environ_base=OUTSIDE).status_code == 403
    assert client.get("/", environ_base=OUTSIDE).status_code == 200


def test_a_forwarded_for_header_cannot_claim_loopback_behind_the_proxy(app):
    # nginx appends the real client to X-Forwarded-For; ProxyFix trusts only that last hop
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)
    response = app.test_client().get("/stations/coverage", environ_base=OUTSIDE,
                                     headers={"X-Forwarded-For": "127.0.0.1, 203.0.113.7"})
    assert response.status_code == 403


def test_workers_share_one_secret_and_keep_it_private(tmp_path):
    folder = tmp_path/"instance"
    assert instance_secret(folder) == instance_secret(folder)
    assert len(instance_secret(folder)) == 64
    assert os.stat(folder/"secret_key").st_mode & 0o777 == 0o600
    assert [path.name for path in folder.iterdir()] == ["secret_key"]


def test_a_configured_secret_key_is_used(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path/"instance"))
    app.secret_key = "configured"
    protect_api(app, set())
    assert not (tmp_path/"instance").exists()
