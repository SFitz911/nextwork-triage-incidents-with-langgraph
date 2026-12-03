import os, subprocess, sys, tempfile

def run(*args, **env):
    e = {**os.environ, **env}
    return subprocess.run([sys.executable, "triage.py", *args], capture_output=True, text=True, env=e).stdout

def test_crash_resume_reruns_only_unfinished(tmp_path):
    db = str(tmp_path / "t.db")
    out = run("start", "INC-2041", TRIAGE_DB=db, CRASH_AGENT="metrics")
    assert "[logs]" in out and "[deploys]" in out and "crashed" in out
    out = run("resume", "INC-2041", TRIAGE_DB=db)
    assert "[metrics]" in out and "[logs]" not in out and "[deploys]" not in out

def test_pauses_until_every_team_decides(tmp_path):
    db = str(tmp_path / "t.db")
    run("start", "INC-2041", TRIAGE_DB=db)
    out = run("approve", "INC-2041", "payments", TRIAGE_DB=db)
    assert "waiting on: ['checkout']" in out
    out = run("approve", "INC-2041", "checkout", TRIAGE_DB=db)
    assert "runbook published" in out

def page(db):
    return subprocess.run([sys.executable, "status_page.py", "--once"], capture_output=True, text=True, env={**os.environ, "TRIAGE_DB": db}).stdout

def checkpoints(db):
    import sqlite3
    c = sqlite3.connect(db); n = c.execute("select count(*) from checkpoints").fetchone()[0] + c.execute("select count(*) from writes").fetchone()[0]; c.close(); return n

def test_status_page_is_read_only_and_tracks_each_phase(tmp_path):
    db = str(tmp_path / "t.db")
    run("start", "INC-2041", TRIAGE_DB=db, CRASH_AGENT="metrics")
    before = checkpoints(db); html = page(db)
    assert checkpoints(db) == before, "rendering must not advance or write the checkpoint"
    assert "Investigating" in html and "pending: metrics" in html and "Not published yet" in html
    run("resume", "INC-2041", TRIAGE_DB=db); run("approve", "INC-2041", "payments", TRIAGE_DB=db)
    html = page(db)
    assert "Waiting on team approval" in html and "<li>checkout:" in html and "APPROVED</b> (payments)" in html
    run("reject", "INC-2041", "checkout", TRIAGE_DB=db)
    html = page(db)
    assert "Resolved: runbook published" in html and "REJECTED</b> (checkout)" in html and "# Runbook INC-2041" in html

def test_status_page_serves_http_and_refuses_writes(tmp_path):
    import socket, time, urllib.request, urllib.error
    db = str(tmp_path / "t.db"); run("start", "INC-2041", TRIAGE_DB=db)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    p = subprocess.Popen([sys.executable, "status_page.py", "--port", str(port)], env={**os.environ, "TRIAGE_DB": db}, stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try: body = urllib.request.urlopen(f"http://127.0.0.1:{port}/INC-2041").read().decode(); break
            except OSError: time.sleep(0.2)
        assert "Waiting on team approval" in body
        try: urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/INC-2041", b"x", method="POST")); assert False
        except urllib.error.HTTPError as e: assert e.code == 405
    finally:
        p.terminate()
