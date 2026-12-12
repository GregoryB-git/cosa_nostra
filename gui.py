"""Operator GUI: `python gui.py` then open http://127.0.0.1:8000
Edit cards/rules/flow in the Content tab, start a live game, log each real turn.
When an action draws a physical card, the operator is asked which card it was."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from game import CONTENT, GangsterGame, NeedCard, load_content

HERE = os.path.dirname(os.path.abspath(__file__))
SAVE = os.path.join(HERE, "session.json")
SESSION = {}          # content snapshot, names, setup draws, log -> everything needed to replay
STATE, LINES = None, []


def build(sess):
    """Replay a session from scratch; returns (state, log lines)."""
    game = GangsterGame({"players": len(sess["names"])}, sess["content"])
    s = game.new_initial_state(feed=sess["setup"], names=sess["names"])
    lines = []
    for e in sess["log"]:
        lines.append(describe(s, e["action"], e["draws"]))
        s.feed = list(e["draws"])
        s.apply_action(e["action"])
    return s, lines


def describe(s, a, draws):
    txt = f"R{s.turn // s.cfg.n + 1} {s.players[s.cur].name}: {s.action_to_string(s.cur, a)}"
    return txt + (f"  (drew {', '.join(draws)})" if draws else "")


def payload():
    return {"has_game": STATE is not None, "snapshot": STATE and STATE.snapshot(), "log": LINES}


def need(e):
    return {"need": e.deck, "options": e.options}


def save():
    with open(SAVE, "w", encoding="utf-8") as f:
        json.dump(SESSION, f, indent=1)


def api(path, body):
    global STATE, LINES, SESSION
    if path == "state":
        return payload()
    if path == "content":
        if body is None:
            return load_content()
        GangsterGame({"players": 3}, body)                 # validates
        with open(CONTENT, "w", encoding="utf-8") as f:
            json.dump(body, f, indent=2)
        return {"ok": True}
    if path == "new":
        names = [n.strip() for n in body["names"] if n.strip()]
        sess = {"content": load_content(), "names": names, "setup": body["draws"], "log": []}
        try:
            STATE, LINES = build(sess)
        except NeedCard as e:
            return need(e)
        SESSION = sess
    elif path == "act":
        a, draws = body["action"], body["draws"]
        if a not in STATE.legal_actions():
            raise ValueError("illegal action")
        line, s2 = describe(STATE, a, draws), STATE.clone()
        s2.feed = list(draws)
        try:
            s2.apply_action(a)
        except NeedCard as e:
            return need(e)
        STATE = s2
        LINES.append(line)
        SESSION["log"].append({"action": a, "draws": draws})
    elif path == "undo":
        if SESSION["log"]:
            SESSION["log"].pop()
            STATE, LINES = build(SESSION)
    save()
    return payload()


class Handler(BaseHTTPRequestHandler):
    def _send(self, data, ctype="application/json", code=200):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _api(self, body):
        try:
            self._send(api(self.path[5:], body))
        except Exception as e:                              # shown to the operator
            self._send({"error": f"{type(e).__name__}: {e}"}, code=400)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api(None)
        with open(os.path.join(HERE, "gui.html"), "rb") as f:
            self._send(f.read(), "text/html")

    def do_POST(self):
        self._api(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    if os.path.exists(SAVE):
        with open(SAVE, encoding="utf-8") as f:
            SESSION = json.load(f)
        STATE, LINES = build(SESSION)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"Operator GUI: http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()