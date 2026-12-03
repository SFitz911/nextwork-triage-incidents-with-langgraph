"""Secret mission: a live, read-only status page for every saved incident.
Reads the LangGraph SQLite checkpoint directly (get_state only: it never invokes, resumes or approves anything)
and serves one page per incident with findings, team decisions, who it's waiting on, and the runbook.
Usage: python status_page.py [--port 8765]   then open http://127.0.0.1:8765/
       python status_page.py --once           print the HTML for every incident (used by the tests)"""
import html, os, sqlite3, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote
import triage

E = html.escape


def incidents():
    db = sqlite3.connect(f"file:{triage.DB}?mode=ro", uri=True)   # read-only connection for listing threads
    try:
        return sorted({r[0] for r in db.execute("SELECT DISTINCT thread_id FROM checkpoints")})
    except sqlite3.OperationalError:
        return []
    finally:
        db.close()


def snapshot(app, inc):
    st = app.get_state({"configurable": {"thread_id": inc}})
    v = st.values
    waiting = [i.value for t in st.tasks for i in t.interrupts]
    errors = [t.name for t in st.tasks if t.error]
    done = {f["agent"] for f in v.get("findings", [])}
    pending = sorted(set(triage.SPECIALISTS) - done)
    if v.get("runbook"): phase = "Resolved: runbook published"
    elif waiting: phase = "Waiting on team approval"
    elif pending: phase = "Investigating (specialist pending or crashed: needs resume)"
    else: phase = "In progress"
    return dict(inc=inc, title=triage.DATA.get(inc, {}).get("title", ""), phase=phase, findings=v.get("findings", []),
                decisions=v.get("decisions", []), waiting=waiting, pending=pending, runbook=v.get("runbook", ""), next=list(st.next))


def page(s):
    rows = "".join(f"<tr><td>{E(f['agent'])}</td><td>{E(f.get('by','rules'))}</td><td>{E(f['summary'])}</td><td>{E(f['suspect'])}</td></tr>" for f in sorted(s["findings"], key=lambda f: f["agent"]))
    dec = "".join(f"<li><b>{E(d['decision'].upper())}</b> ({E(d['team'])}) {E(d['action'])}</li>" for d in s["decisions"]) or "<li>none yet</li>"
    wait = "".join(f"<li>{E(w['team'])}: {E(w['action'])}</li>" for w in s["waiting"]) or "<li>nobody</li>"
    pend = ", ".join(s["pending"]) or "none"
    rb = f"<pre>{E(s['runbook'])}</pre>" if s["runbook"] else "<p><i>Not published yet.</i></p>"
    return (f"<section><h2>{E(s['inc'])}: {E(s['title'])}</h2><p class=phase>{E(s['phase'])}</p>"
            f"<h3>Findings</h3><table><tr><th>Specialist</th><th>By</th><th>Summary</th><th>Suspect</th></tr>{rows}</table>"
            f"<p>Specialists still pending: {E(pend)}</p><h3>Waiting on</h3><ul>{wait}</ul><h3>Team decisions</h3><ul>{dec}</ul>"
            f"<h3>Runbook</h3>{rb}</section>")


def render(only=None):
    app = triage.build()
    incs = [only] if only else incidents()
    body = "".join(page(snapshot(app, i)) for i in incs) or "<p>No saved incidents.</p>"
    nav = " · ".join(f"<a href='/{E(i)}'>{E(i)}</a>" for i in incidents())
    return ("<!doctype html><meta charset=utf-8><meta http-equiv=refresh content=5><title>Incident status</title>"
            "<style>body{font-family:system-ui;max-width:900px;margin:2em auto}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}.phase{font-weight:bold;color:#a40}</style>"
            f"<h1>Incident status (read-only, refreshes every 5 s)</h1><p><a href='/'>all</a> · {nav}</p>{body}")


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        inc = unquote(self.path.strip("/")) or None
        if inc and inc not in incidents():
            self.send_response(404); self.end_headers(); self.wfile.write(b"unknown incident"); return
        out = render(inc).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(out)

    def do_POST(self):   # read-only: no writes of any kind
        self.send_response(405); self.end_headers()

    def log_message(self, *a): pass


if __name__ == "__main__":
    if "--once" in sys.argv:
        print(render())
    else:
        port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
        print(f"serving http://127.0.0.1:{port}/ from {triage.DB}"); HTTPServer(("127.0.0.1", port), H).serve_forever()
