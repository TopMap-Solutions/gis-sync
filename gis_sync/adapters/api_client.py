"""Central Hub HTTP client using QGIS network and TLS/proxy settings."""

import json
try:
    from urllib.parse import urlencode, urljoin
except ImportError:  # pragma: no cover - retained for old bundled Python
    from urllib import urlencode
    from urlparse import urljoin

from qgis.PyQt.QtCore import QByteArray, QEventLoop, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.core import QgsNetworkAccessManager


class ApiError(RuntimeError):
    def __init__(self, message, status=None, code=None):
        RuntimeError.__init__(self, message)
        self.status = status
        self.code = code


class CentralHubClient(object):
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/") + "/"
        self.access_token = None
        self.identity = None

    def disconnect(self):
        """Forget all authentication state held by this client."""
        self.access_token = None
        self.identity = None

    def _url(self, path, query=None):
        url = urljoin(self.base_url, path.lstrip("/"))
        if query:
            values = [(key, value) for key, value in query.items() if value not in (None, "")]
            if values:
                url += "?" + urlencode(values)
        return url

    def _request(self, method, path, body=None, query=None, authenticated=True):
        request = QNetworkRequest(QUrl(self._url(path, query)))
        request.setRawHeader(QByteArray(b"Accept"), QByteArray(b"application/json"))
        # Classification edits and newly published versions must be visible on
        # the very next refresh. QGIS's shared network manager may otherwise
        # satisfy a GET from its disk cache immediately after a successful POST.
        request.setRawHeader(
            QByteArray(b"Cache-Control"), QByteArray(b"no-cache, no-store")
        )
        request.setAttribute(
            QNetworkRequest.CacheLoadControlAttribute,
            QNetworkRequest.AlwaysNetwork,
        )
        request.setAttribute(QNetworkRequest.CacheSaveControlAttribute, False)
        if authenticated:
            if not self.access_token:
                raise ApiError("Connect to Central Hub first.", status=401)
            request.setRawHeader(
                QByteArray(b"Authorization"),
                QByteArray(("Bearer " + self.access_token).encode("utf-8")),
            )
        manager = QgsNetworkAccessManager.instance()
        if method == "GET":
            reply = manager.get(request)
        elif method == "DELETE":
            reply = manager.deleteResource(request)
        else:
            request.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
            reply = manager.post(request, QByteArray(json.dumps(body or {}).encode("utf-8")))
        loop = QEventLoop()
        reply.finished.connect(loop.quit)
        loop.exec_()
        status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        raw = bytes(reply.readAll())
        error_text = reply.errorString()
        reply.deleteLater()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            raise ApiError("Central Hub returned a non-JSON response.", status=status)
        if status is None or int(status) >= 400:
            envelope = payload.get("error", {}) if isinstance(payload, dict) else {}
            message = envelope.get("message") or payload.get("detail") or error_text
            raise ApiError(message or "Central Hub request failed.", status=status,
                           code=envelope.get("code"))
        return payload

    def login(self, username, password):
        # A failed re-login must never leave an older bearer token active.
        self.disconnect()
        payload = self._request(
            "POST", "/api/v1/auth/login/",
            {"username": username, "password": password}, authenticated=False,
        )
        token = payload.get("access")
        if not token:
            raise ApiError("Central Hub did not return an access token.")
        self.access_token = token
        self.identity = {"role": payload.get("role"), "roles": payload.get("roles", []),
                         "username": username}
        return self.identity

    def capabilities(self):
        return self._request("GET", "/api/v1/capabilities/")

    def datasets(self):
        return self._request("GET", "/api/v1/datasets/")

    def versions(self, dataset, barangay=None, plan_type=None):
        query = {}
        if barangay:
            query["barangay"] = barangay
        if plan_type:
            query["plan_type"] = plan_type
        return self._request(
            "GET", "/api/v1/datasets/{0}/versions/".format(dataset),
            query=query or None,
        )

    def features(self, dataset, revision="current", cursor=None, limit=5000,
                 barangay=None, plan_type=None, hazard_category=None):
        query = {"revision": revision, "cursor": cursor, "limit": limit, "crs": "EPSG:4326"}
        if barangay:
            query["barangay"] = barangay
        if plan_type:
            query["plan_type"] = plan_type
        if hazard_category:
            query["hazard_category"] = hazard_category
        return self._request(
            "GET", "/api/v1/datasets/{0}/features/".format(dataset),
            query=query,
        )

    def boundaries(self):
        """Fetch the selected LGU's barangay boundaries as GeoJSON.

        A read-only reference overlay; the server scopes it to the deployment
        and the plugin never writes it back.
        """
        return self._request("GET", "/api/v1/boundaries/features/")

    def classifications(self, bank=None):
        query = {"bank": bank}
        return self._request("GET", "/api/v1/classifications/", query=query)

    def save_classification(self, payload):
        return self._request("POST", "/api/v1/classifications/", body=payload)

    def import_classifications(self, rows):
        return self._request(
            "POST", "/api/v1/classifications/import/", body={"rows": rows}
        )

    def remove_classification(self, term_id):
        return self._request(
            "DELETE", "/api/v1/classifications/{0}/".format(term_id)
        )

    def submit_draft(self, dataset, payload):
        """Stage a validated draft submission for a dataset.

        Posts to the versioned-draft endpoint. The server owns validation,
        versioning, and the publication decision; this only transports an
        already-validated payload over the authenticated channel.
        """
        return self._request(
            "POST", "/api/v1/datasets/{0}/submissions/".format(dataset), body=payload,
        )
