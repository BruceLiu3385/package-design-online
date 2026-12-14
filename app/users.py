"""Administrator-managed website users; public views contain no password hashes."""
import os,re,secrets,sqlite3,time
from . import store as s

def init():
    with s.connect() as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS user_settings (
            user_id TEXT PRIMARY KEY REFERENCES users(id),role TEXT NOT NULL DEFAULT 'user',
            enabled INTEGER NOT NULL DEFAULT 1,account_id TEXT,seeded INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS admin_audit (
            id TEXT PRIMARY KEY,admin_id TEXT NOT NULL,action TEXT NOT NULL,target TEXT NOT NULL,created REAL NOT NULL);''')
    for row in s.query('SELECT id FROM users'):settings(row['id'])

def settings(uid):
    row=s.query('SELECT id,username FROM users WHERE id=?',(uid,),one=True)
    if not row:raise ValueError('使用者不存在')
    s.execute('INSERT OR IGNORE INTO user_settings VALUES (?,?,?,?,?,?)',(uid,'admin' if row['username']==os.environ.get('STUDIO_ADMIN_USERNAME','bruce') else 'user',1,None,0,time.time()))
    return s.query('SELECT u.id,u.username,x.role,x.enabled,x.account_id,x.created FROM users u JOIN user_settings x ON x.user_id=u.id WHERE u.id=?',(uid,),one=True)

def bootstrap(aid):
    for row in s.query('SELECT id FROM users'):settings(row['id'])
    s.execute('UPDATE user_settings SET account_id=?,seeded=1 WHERE seeded=0',(aid,))

def public(row):return {key:row.get(key) for key in ('id','username','role','enabled','account_id','created')}

def catalog():
    for row in s.query('SELECT id FROM users'):settings(row['id'])
    return s.query('''SELECT u.id,u.username,x.role,x.enabled,x.account_id,x.created,
        (SELECT count(*) FROM projects p WHERE p.user_id=u.id) AS project_count
        FROM users u JOIN user_settings x ON x.user_id=u.id ORDER BY x.role,u.username''')

def audit(admin,action,target):s.execute('INSERT INTO admin_audit VALUES (?,?,?,?,?)',(s.uid(),admin,action,target,time.time()))

def valid_password(value):
    if not isinstance(value,str) or not 12<=len(value)<=200:raise ValueError('密码需为 12–200 个字符')
    return value

def create(admin,username,password,aid):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{2,39}',username):raise ValueError('用户名需为 3–40 个字母、数字、下划线、点或短横线')
    secret=valid_password(password) if password is not None else secrets.token_urlsafe(18)
    uid=s.uid();now=time.time();encoded=s.password_hash(secret)
    try:
        with s.connect() as db:
            if db.execute('SELECT count(*) FROM users').fetchone()[0]>=30:raise ValueError('当前服务器最多配置 30 个使用者')
            db.execute('INSERT INTO users VALUES (?,?,?)',(uid,username,encoded))
            db.execute('INSERT INTO user_settings VALUES (?,?,?,?,?,?)',(uid,'user',1,aid,1,now))
            db.execute('INSERT INTO admin_audit VALUES (?,?,?,?,?)',(s.uid(),admin,'user.create',uid,now))
    except sqlite3.IntegrityError as exc:raise ValueError('用户名已存在') from exc
    return {'user':public(settings(uid)),'initial_password':secret}

def update(admin,uid,changes):
    row=settings(uid)
    if row['role']=='admin' and changes.get('enabled') is False:raise ValueError('不能停用管理员账号')
    if 'password' in changes:valid_password(changes['password'])
    with s.connect() as db:
        if 'account_id' in changes:db.execute('UPDATE user_settings SET account_id=?,seeded=1 WHERE user_id=?',(changes['account_id'],uid))
        if 'enabled' in changes:db.execute('UPDATE user_settings SET enabled=? WHERE user_id=?',(int(changes['enabled']),uid))
        if 'password' in changes:db.execute('UPDATE users SET password_hash=? WHERE id=?',(s.password_hash(changes['password']),uid))
        if 'password' in changes or changes.get('enabled') is False:db.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
        db.execute('INSERT INTO admin_audit VALUES (?,?,?,?,?)',(s.uid(),admin,'user.password' if 'password' in changes else 'user.update',uid,time.time()))
    return public(settings(uid))
