"""A small HTTPS browser for the hosted-mode tests: one object = one signed-in person."""
import http.client
import json


class Browser:
    """A browser: keeps the cookie, sends the page's token and the stamp of the buttons it shows."""
    port = tls = None        # set these first

    def __init__(self):
        self.cookie = self.token = self.rev = None

    def open(self, method, path, body=None, headers=None, raw=False, host=None):
        con = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.tls, timeout=30)
        h = {"Host": host or "localhost:%d" % self.port}
        if path == "/api/run" and isinstance(body, dict):
            body = dict({"rev": self.rev}, **body)
        if self.cookie:
            h["Cookie"] = self.cookie
        if self.token and method == "POST":
            h["X-Token"] = self.token
        if body is not None and not isinstance(body, bytes):
            body, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        h.update(headers or {})
        con.request(method, path, body, {k: v for k, v in h.items() if v is not None})
        r = con.getresponse()
        r.con = con
        if raw:
            return r
        data = r.read().decode("utf-8")
        con.close()
        r.text = data
        try:
            r.json = json.loads(data)
        except ValueError:
            r.json = None
        return r

    def login(self, user, pw, vm_user=None, vm_pw=None):
        r = self.open("POST", "/api/login", {"username": user, "password": pw, "gateways": [
            {"username": user.lower() + "-vm" if vm_user is None else vm_user, "password": pw + "-vm" if vm_pw is None else vm_pw}]})
        if r.status == 200:
            self.set_cookie = r.getheader("Set-Cookie")
            self.cookie = self.set_cookie.split(";")[0]
            page = self.open("GET", "/").text
            self.token = page.split('const TOKEN = "')[1].split('"')[0]
            self.load()
        return r

    def load(self):
        """What the page does at the start and after a change of the buttons."""
        self.cfg = self.open("GET", "/api/config").json
        self.rev = self.cfg["rev"]
        return self.cfg

    def run(self, button, **extra):
        r = self.open("POST", "/api/run", dict({"button": button, "values": {}}, **extra))
        return r, (r.text.split("\x1e") + [""])[:2]
