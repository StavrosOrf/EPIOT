"""Keep the JSON API to the web interface this application serves.

Every page load carries a signed, expiring token (a <meta> tag), and the
browser modules send it back in the X-EPIOT-Token header. Requests from
elsewhere are refused with 403:

- without a valid token: curl, scripts, a token copied into another tool
  after it expired;
- that a browser marks as cross-site (Sec-Fetch-Site): another website's
  JavaScript. The custom header already forces a CORS preflight, which this
  application never answers, so this is a second line.

Requests from this machine (loopback) skip both checks, so health checks,
benchmarks and scripts on the server keep working. Behind nginx the client
address is the last X-Forwarded-For hop (ProxyFix x_for=1), which a client
cannot forge.

This is not authentication: anything that loads the page like a browser can
read the token. Put the site behind a login when data must stay private.
"""
import ipaddress
import os
import secrets

from flask import jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

HEADER = "X-EPIOT-Token"
EXPIRED_HEADER = "X-EPIOT-Token-Expired"
MAX_AGE = 24*3600  # seconds; an older page renews its token (static/scripts/api.js)
SALT = "epiot-api"


def instance_secret(folder):
    """A random key kept in the instance folder, shared by all gunicorn workers.

    The first process to start writes it; os.link refuses to replace an
    existing file, so workers starting together agree on one key.
    """
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "secret_key")
    if not os.path.exists(path):
        draft = f"{path}.{os.getpid()}.tmp"
        with open(draft, "w", encoding="ascii") as file:
            file.write(secrets.token_hex(32))
        os.chmod(draft, 0o600)
        try:
            os.link(draft, path)
        except FileExistsError:
            pass
        finally:
            os.remove(draft)
    with open(path, encoding="ascii") as file:
        return file.read().strip()


def loopback(address):
    try:
        return ipaddress.ip_address(address or "").is_loopback
    except ValueError:
        return False


def protect_api(app, blueprints, endpoints=()):
    """Refuse requests to these blueprints and endpoints that do not come from the page.

    Returns the function that issues a token for a page to render.
    """
    if not app.secret_key:
        app.secret_key = instance_secret(app.instance_path)
    serializer = URLSafeTimedSerializer(app.secret_key, salt=SALT)
    blueprints, endpoints = set(blueprints), set(endpoints)

    def refuse(message, expired=False):
        response = jsonify(error=message)
        response.status_code = 403
        response.headers["Cache-Control"] = "no-store"
        if expired:
            response.headers[EXPIRED_HEADER] = "1"
        return response

    @app.before_request
    def only_from_the_page():
        if request.blueprint not in blueprints and request.endpoint not in endpoints:
            return None
        if loopback(request.remote_addr):
            return None
        if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return refuse("Cross-site API requests are not allowed")
        token = request.headers.get(HEADER)
        if not token:
            return refuse("The API is only available to the EPIOT web interface")
        try:
            serializer.loads(token, max_age=MAX_AGE)
        except SignatureExpired:
            return refuse("The page has expired; reload it", expired=True)
        except BadSignature:
            return refuse("The API is only available to the EPIOT web interface")
        return None

    return lambda: serializer.dumps("page")
