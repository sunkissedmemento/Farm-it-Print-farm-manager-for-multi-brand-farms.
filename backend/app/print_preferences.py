"""Persistent per-device operator configuration; never authorizes another IP/model."""
import sqlite3, math
from . import config

def _db():
    db=sqlite3.connect(config.DATA_DIR/'farm.db',timeout=10)
    db.execute('CREATE TABLE IF NOT EXISTS creality_print_preferences (pid INTEGER PRIMARY KEY, identity TEXT NOT NULL, enabled INTEGER NOT NULL, nozzle REAL, substitute INTEGER NOT NULL)')
    return db

def identity(s):
    return '|'.join(str(s.get(k) or '') for k in ('ip','model_short','serial','hardware_serial','mac'))

def get(s):
    db=_db()
    try: row=db.execute('SELECT enabled,nozzle,substitute FROM creality_print_preferences WHERE pid=? AND identity=?',(s['id'],identity(s))).fetchone()
    finally:db.close()
    return dict(enabled=bool(row[0]),nozzle=row[1],substitute=bool(row[2])) if row else dict(enabled=True,nozzle=None,substitute=True)

def save(s,enabled,nozzle,substitute):
    if nozzle is not None and (not math.isfinite(nozzle) or not .1<=nozzle<=2):raise ValueError('Invalid nozzle diameter')
    if s.get('print',{}).get('nozzle_diameter') is not None: nozzle=None
    if enabled and (not s.get('online') or s.get('model_source')!='reported' or s.get('model_conflict')):raise ValueError('Connect and verify the printer model first')
    db=_db()
    try:
        with db:db.execute('INSERT OR REPLACE INTO creality_print_preferences VALUES (?,?,?,?,?)',(s['id'],identity(s),int(enabled),nozzle,int(substitute)))
    finally:db.close()
    return get(s)
