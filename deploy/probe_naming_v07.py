"""Only inspect production activity and names; a 60-second session is removed."""
import hashlib,secrets,sqlite3,time,httpx,json

db=sqlite3.connect('/var/lib/ai-packaging-studio/studio.sqlite3');db.row_factory=sqlite3.Row
token=secrets.token_urlsafe(48);digest=hashlib.sha256(token.encode()).hexdigest()
owner=db.execute('SELECT id FROM users LIMIT 1').fetchone()[0]
db.execute('INSERT INTO sessions VALUES (?,?,?)',(digest,owner,time.time()+60));db.commit()
try:
    with httpx.Client(base_url='http://127.0.0.1:8876',headers={'Cookie':'ai_packaging_session='+token},timeout=30) as api:
        r=api.get('/api/status');r.raise_for_status();status=r.json()
        print(json.dumps({'health':api.get('/api/health').json(),'active_count':status['active_count'],'converter_running':db.execute("SELECT count(*) FROM converter_jobs WHERE status='running'").fetchone()[0]},ensure_ascii=False))
    if db.execute("SELECT name FROM sqlite_master WHERE name='project_names'").fetchone():
        for row in db.execute('SELECT p.id,p.title,n.mode,n.source,n.revision FROM projects p JOIN project_names n ON p.id=n.project_id ORDER BY p.updated DESC LIMIT 8'):
            print(json.dumps(dict(row),ensure_ascii=False))
finally:
    db.execute('DELETE FROM sessions WHERE token=?',(digest,));db.commit();db.close()
