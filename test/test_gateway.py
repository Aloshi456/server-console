"""SSH gateway (jump host) support, tested against two real SSH servers started here
(a gateway that forwards, and a target server that runs commands). No network needed.
    python test/test_gateway.py        (from the repo root; runs gen.py first; needs paramiko + flask)"""
import json, os, select, socket, subprocess, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
subprocess.check_call([sys.executable, os.path.join(ROOT, "gen.py")], stdout=subprocess.DEVNULL)
APP = os.path.join(ROOT, "out", "ServerConsole_Builder")
sys.path.insert(0, APP); sys.argv = ["x"]
import logging
import paramiko
import server_console as sc
logging.getLogger("paramiko").setLevel(logging.CRITICAL)   # the test servers' expected disconnects are not errors

TMP = tempfile.mkdtemp()
sc.KNOWN_HOSTS = os.path.join(TMP, "known_hosts"); sc.AUDIT_PATH = os.path.join(TMP, "audit.log")


# ------------------------------------------------------------------ tiny SSH servers
class Iface(paramiko.ServerInterface):
    def __init__(self, users, forward, pubkeys):
        self.users, self.forward, self.pubkeys, self.dest = users, forward, pubkeys, {}

    def get_allowed_auths(self, username): return "password,publickey"
    def check_auth_password(self, u, p): return paramiko.AUTH_SUCCESSFUL if self.users.get(u) == p else paramiko.AUTH_FAILED
    def check_auth_publickey(self, u, key):
        return paramiko.AUTH_SUCCESSFUL if any(key.get_base64() == k.get_base64() for k in self.pubkeys) else paramiko.AUTH_FAILED
    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        if not self.forward:
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        try:
            self.dest[chanid] = socket.create_connection(destination, timeout=3)
        except OSError:
            return paramiko.OPEN_FAILED_CONNECT_FAILED
        return paramiko.OPEN_SUCCEEDED
    def check_channel_pty_request(self, *a): return True
    def check_channel_exec_request(self, channel, command):
        def run():
            try:
                time.sleep(0.05); channel.sendall(b"ran: " + command + b"\n"); channel.send_exit_status(0); channel.close()
            except (EOFError, OSError, paramiko.SSHException):
                pass          # the test dropped this connection on purpose
        threading.Thread(target=run, daemon=True).start()
        return True


def relay(ch, s):
    try:
        while True:
            r, _, _ = select.select([ch, s], [], [], 1)
            if ch in r:
                d = ch.recv(32768)
                if not d: break
                s.sendall(d)
            if s in r:
                d = s.recv(32768)
                if not d: break
                ch.sendall(d)
    except Exception:
        pass
    finally:
        for x in (ch, s):
            try:
                x.close()
            except Exception:
                pass          # the other side is already gone (the test drops connections on purpose)


def server(users, forward=False, pubkeys=()):
    """Start an SSH server on a free port; returns (port, transports list)."""
    key = paramiko.RSAKey.generate(2048)
    ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(50)
    transports = []

    def chans(t, iface):
        while t.is_active():
            ch = t.accept(1)
            if ch is None: continue
            s = iface.dest.pop(ch.get_id(), None)
            if s: threading.Thread(target=relay, args=(ch, s), daemon=True).start()

    def loop():
        while True:
            c, _ = ls.accept()
            t = paramiko.Transport(c); t.add_server_key(key); iface = Iface(users, forward, pubkeys)
            try:
                t.start_server(server=iface)
            except Exception:
                continue
            transports.append(t)
            threading.Thread(target=chans, args=(t, iface), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return ls.getsockname()[1], transports


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


gw_key = paramiko.RSAKey.generate(2048)
KEYF = os.path.join(TMP, "gw_key"); gw_key.write_private_key_file(KEYF)
T, _ = server({"tech": "srvpw", "ops": "same1"})
G, g_transports = server({"jump": "gwpw", "ops": "same1"}, forward=True, pubkeys=[gw_key])
G_NOFWD, _ = server({"jump": "gwpw"}, forward=False)
G2, _ = server({"hop2": "gw2pw", "ops": "same1"}, forward=True)          # second gateway in a chain
G2_NOFWD, _ = server({"hop2": "gw2pw"}, forward=False)
DEAD = free_port()

ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1


def run(m, cmd="echo hi"):
    ch = m.open(cmd, pty=False); out = b""
    while True:
        d = ch.recv(4096)
        if not d: break
        out += d
    return out.decode(), ch.recv_exit_status()


def mgr(**gw):
    srv = {"host": "127.0.0.1", "port": T, "username": "tech", "auth": "password"}
    if gw: srv["gateway"] = dict({"host": "127.0.0.1", "port": G}, **gw)
    return sc.SSHManager(srv)


# 1. no gateway: unchanged behaviour
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "tech", "auth": "password"})
check(not m.connect() and m.status()["prompt"]["for"] == "server", m.status())
check(m.connect("srvpw") and "via" not in m.target, m.message)
out, code = run(m); check(out.strip() == "ran: echo hi" and code == 0, (out, code)); m._close()

# 2. gateway with its own password: gateway asked first, wrong passwords re-asked per hop
m = mgr(username="jump", auth="password")
check(not m.connect() and m.status()["prompt"] == {"for": "gateway", "target": "jump@127.0.0.1:%d" % G, "kind": "password", "shared": False, "index": 1, "count": 1}, m.status())
check(not m.connect("bad") and m.state == "need_password" and "Wrong username or password for the gateway" in m.message and m.status()["prompt"]["for"] == "gateway", m.message)
check(not m.connect("gwpw") and m.status()["prompt"]["for"] == "server", m.status())
check(not m.connect("bad") and "Wrong username or password for tech@127.0.0.1" in m.message and m.status()["prompt"]["for"] == "server", m.message)
check(m.connect("srvpw") and m.state == "connected" and m.target == "tech@127.0.0.1:%d via jump@127.0.0.1:%d" % (T, G), (m.message, m.target))
out, code = run(m, "uptime"); check(out.strip() == "ran: uptime" and code == 0, out)
check(m.alive() and m.gw_client is not None, "not alive")

# 3. the gateway connection drops: open() reconnects through the gateway by itself (passwords kept)
m.gw_client.get_transport().close(); time.sleep(0.3)
check(not m.alive(), "should notice the gateway drop")
out, code = run(m, "df -h"); check(out.strip() == "ran: df -h" and m.alive(), out); m._close()

# 4. "same" login: one prompt, used for the gateway and the server
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "ops", "auth": "password", "gateway": {"host": "127.0.0.1", "port": G}})
st = (m.connect(), m.status())[1]
check(st["prompt"]["for"] == "server" and st["prompt"]["shared"] and "also used for the gateway ops@127.0.0.1" in st["message"], st)
check(m.connect("same1") and m.state == "connected", m.message); m._close()
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "ops", "auth": "password", "gateway": {"host": "127.0.0.1", "port": G}})
check(not m.connect("wrong") and "Wrong username or password for the gateway" in m.message and m.status()["prompt"]["for"] == "server", m.message)

# 5. gateway login with an SSH key: only the server password is asked
m = mgr(username="jump", auth="key", key_file=KEYF)
check(not m.connect() and m.status()["prompt"]["for"] == "server", m.status())
check(m.connect("srvpw") and m.state == "connected", m.message); m._close()

# 6. gateway unreachable / cannot reach the server / forwarding disabled
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "tech", "password": "srvpw", "gateway": {"host": "127.0.0.1", "port": DEAD, "username": "jump", "auth": "password", "password": "gwpw"}})
check(not m.connect() and m.state == "error" and m.message.startswith("Can't reach the gateway 127.0.0.1:%d" % DEAD), m.message)
m = sc.SSHManager({"host": "127.0.0.1", "port": DEAD, "username": "tech", "password": "srvpw", "gateway": {"host": "127.0.0.1", "port": G, "username": "jump", "auth": "password", "password": "gwpw"}})
check(not m.connect() and m.state == "error" and "could not open a connection to 127.0.0.1:%d" % DEAD in m.message, m.message)
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "tech", "password": "srvpw", "gateway": {"host": "127.0.0.1", "port": G_NOFWD, "username": "jump", "auth": "password", "password": "gwpw"}})
check(not m.connect() and m.state == "error" and "AllowTcpForwarding" in m.message, m.message)

# 7. host identities remembered for both hops; audit names the gateway
kh = open(sc.KNOWN_HOSTS).read()
check("[127.0.0.1]:%d" % G in kh and "[127.0.0.1]:%d" % T in kh, kh[:200])
au = open(sc.AUDIT_PATH, encoding="utf-8").read()
check("via jump@127.0.0.1" in au and "LOGIN_FAILED" in au and "RECONNECT" in au, au[-300:])

# 8. a chain of two gateways: PC -> G (own password) -> G2 (own password) -> T, asked hop by hop
chain = lambda g2port=G2, **extra: sc.SSHManager(dict({"host": "127.0.0.1", "port": T, "username": "tech", "auth": "password", "gateway": [
    {"host": "127.0.0.1", "port": G, "username": "jump", "auth": "password"}, {"host": "127.0.0.1", "port": g2port, "username": "hop2", "auth": "password"}]}, **extra))
m = chain()
st = (m.connect(), m.status())[1]
check(st["prompt"]["for"] == "gateway" and st["prompt"]["index"] == 1 and st["prompt"]["count"] == 2 and "gateway 1 of 2 (jump@" in st["message"], st)
check(not m.connect("gwpw") and m.status()["prompt"]["index"] == 2 and "gateway 2 of 2 (hop2@" in m.message, m.message)
check(not m.connect("nope") and "Wrong username or password for gateway 2 of 2" in m.message and m.status()["prompt"]["index"] == 2, m.message)
check(not m.connect("gw2pw") and m.status()["prompt"]["for"] == "server", m.status())
check(m.connect("srvpw") and m.target == "tech@127.0.0.1:%d via jump@127.0.0.1:%d → hop2@127.0.0.1:%d" % (T, G, G2), m.target)
out, code = run(m, "hostname"); check(out.strip() == "ran: hostname" and len(m.gw_clients) == 2 and m.alive(), out)
m.gw_clients[1].get_transport().close(); time.sleep(0.3)                    # middle of the chain drops
check(not m.alive(), "should notice the 2nd gateway drop")
out, code = run(m, "id"); check(out.strip() == "ran: id" and m.alive(), out); m._close()

# 9. chain where both gateways reuse the server login: one prompt for all three logins
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "ops", "auth": "password",
                   "gateway": [{"host": "127.0.0.1", "port": G}, {"host": "127.0.0.1", "port": G2}]})
st = (m.connect(), m.status())[1]
check(st["prompt"]["for"] == "server" and st["prompt"]["shared"] and "gateway 1 of 2" in st["message"] and "gateway 2 of 2" in st["message"], st)
check(m.connect("same1") and m.state == "connected", m.message); m._close()

# 10. chain problems name the gateway: the 2nd gateway can't reach the server / doesn't forward
m = chain(); m.connect("gwpw"); m.connect("gw2pw")
m.server_hop["port"] = DEAD; m.connect("srvpw")
check(m.state == "error" and m.message.startswith("Gateway 2 of 2 (hop2@") and "could not open a connection to 127.0.0.1:%d" % DEAD in m.message, m.message)
m = chain(G2_NOFWD); m.connect("gwpw"); m.connect("gw2pw"); m.connect("srvpw")
check(m.state == "error" and "Gateway 2 of 2" in m.message and "AllowTcpForwarding" in m.message, m.message)
m = sc.SSHManager({"host": "127.0.0.1", "port": T, "username": "tech", "password": "srvpw", "gateway": [{"host": "127.0.0.1", "port": DEAD, "auth": "same"}, {"host": "127.0.0.1", "port": G2}]})
check(not m.connect() and m.message.startswith("Can't reach gateway 1 of 2 at 127.0.0.1:%d" % DEAD), m.message)

# 11. config checks and the header text
cfg = json.load(open(os.path.join(APP, "config.json"), encoding="utf-8"))
check(cfg["server"].get("gateway", "absent") is None and sc.validate_config(cfg) == [], "example config: gateway null")
cfg["server"]["gateway"] = {"host": "gw", "auth": "magic", "port": 0}
e = sc.validate_config(cfg)
check(any("server.gateway.auth must be" in x for x in e) and any("server.gateway.port" in x for x in e), e)
cfg["server"]["gateway"] = {"auth": "key"}
e = sc.validate_config(cfg)
check(any("server.gateway.host is missing" in x for x in e) and any("key_file is empty" in x for x in e), e)
cfg["server"]["gateway"] = {"host": "gw.lab", "username": "jump"}
check(sc.validate_config(cfg) == [] and sc.public_config(cfg, [])["server"]["target"].endswith(" via jump@gw.lab"), sc.public_config(cfg, [])["server"])
cfg["server"]["gateway"] = [{"host": "gw1", "username": "a"}, {"host": "gw2", "port": 2222}]
check(sc.validate_config(cfg) == [] and sc.public_config(cfg, [])["server"]["target"].endswith(" via a@gw1 → tech@gw2:2222"), sc.public_config(cfg, [])["server"])
cfg["server"]["gateway"] = [{"host": "gw1"}, {"auth": "magic"}, "x"]
e = sc.validate_config(cfg)
check(any("server.gateway[2].host is missing" in x for x in e) and any("server.gateway[2].auth must be" in x for x in e) and any("server.gateway[3] must be" in x for x in e), e)
cfg["server"]["gateway"] = []
check(any("empty list" in x for x in sc.validate_config(cfg)), "empty list")
cfg["server"]["gateway"] = [{"host": "g%d" % i} for i in range(6)]
check(any("at most 5" in x for x in sc.validate_config(cfg)), "too many")
print("SSH gateway checks passed:", ok)
