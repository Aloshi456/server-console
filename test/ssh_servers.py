"""Small real SSH servers for the tests (paramiko), all on 127.0.0.1. No network needed.
server(users, ...) starts one. Commands are answered by `on_exec(user, command, channel)`."""
import select
import socket
import threading
import time

import paramiko


def echo(user, command, channel):
    time.sleep(0.05)
    channel.sendall(b"ran: " + command + b"\n")
    channel.send_exit_status(0)
    channel.close()


class Iface(paramiko.ServerInterface):
    def __init__(self, srv):
        self.srv, self.dest, self.user = srv, {}, None

    def get_allowed_auths(self, username):
        return "password,publickey"

    def check_auth_password(self, u, p):
        self.srv.attempts.append(u)
        time.sleep(self.srv.auth_delay)
        if self.srv.auth_drops > 0:            # the network fails while the password is being checked
            self.srv.auth_drops -= 1
            self.transport.close()
            return paramiko.AUTH_FAILED
        if self.srv.users.get(u) != p:
            return paramiko.AUTH_FAILED
        self.user = u
        return paramiko.AUTH_PARTIALLY_SUCCESSFUL if self.srv.mfa else paramiko.AUTH_SUCCESSFUL

    def check_auth_publickey(self, u, key):
        return paramiko.AUTH_SUCCESSFUL if any(key.get_base64() == k.get_base64() for k in self.srv.pubkeys) else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        if kind != "session":
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        return paramiko.OPEN_FAILED_RESOURCE_SHORTAGE if self.srv.full else paramiko.OPEN_SUCCEEDED

    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        if not self.srv.forward:
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        try:
            self.dest[chanid] = socket.create_connection(destination, timeout=3)
        except OSError:
            return paramiko.OPEN_FAILED_CONNECT_FAILED
        return paramiko.OPEN_SUCCEEDED

    def check_channel_pty_request(self, *a):
        return True

    def check_channel_exec_request(self, channel, command):
        self.srv.commands.append((self.user, command.decode()))
        if self.srv.exec_drops > 0:            # it arrived, but the network fails before the answer
            self.srv.exec_drops -= 1
            self.transport.close()
            return False

        def run():
            try:
                self.srv.on_exec(self.user, command, channel)
            except (EOFError, OSError, paramiko.SSHException):
                pass          # the test dropped this connection on purpose
        threading.Thread(target=run, daemon=True).start()
        return True


class MfaIface(Iface):
    def get_allowed_auths(self, username):
        return "keyboard-interactive" if self.user else "password"

    def check_auth_interactive(self, username, submethods):
        return paramiko.InteractiveQuery("", "", ("One-time code: ", False))

    def check_auth_interactive_response(self, responses):
        return paramiko.AUTH_FAILED


def relay(ch, s):
    try:
        while True:
            r, _, _ = select.select([ch, s], [], [], 1)
            if ch in r:
                d = ch.recv(32768)
                if not d:
                    break
                s.sendall(d)
            if s in r:
                d = s.recv(32768)
                if not d:
                    break
                ch.sendall(d)
    except Exception:
        pass
    finally:
        for x in (ch, s):
            try:
                x.close()
            except Exception:
                pass          # the other side is already gone (the test drops connections on purpose)


class Server:
    def __init__(self, users, forward=False, pubkeys=(), on_exec=echo, mfa=False):
        self.users, self.forward, self.pubkeys, self.on_exec, self.mfa = dict(users), forward, pubkeys, on_exec, mfa
        self.attempts, self.transports, self.commands = [], [], []   # usernames of every password try; connections; (user, command)
        self.auth_delay, self.auth_drops, self.exec_drops, self.full = 0, 0, 0, False      # faults the tests switch on
        self.key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(100)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _start(self, c):
        t = paramiko.Transport(c)
        t.add_server_key(self.key)
        iface = (MfaIface if self.mfa else Iface)(self)
        iface.transport = t
        try:
            t.start_server(server=iface)
        except Exception:
            return
        self.transports.append(t)
        while t.is_active():
            ch = t.accept(1)
            s = iface.dest.pop(ch.get_id(), None) if ch is not None else None
            if s:
                threading.Thread(target=relay, args=(ch, s), daemon=True).start()

    def _loop(self):
        while True:
            c, _ = self.sock.accept()
            threading.Thread(target=self._start, args=(c,), daemon=True).start()

    def live(self):
        return sum(1 for t in self.transports if t.is_active())

    def drop_all(self):
        for t in list(self.transports):
            t.close()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p
