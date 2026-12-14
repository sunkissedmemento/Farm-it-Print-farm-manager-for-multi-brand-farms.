"""Firmware-scoped, local preferences; defaults preserve prior behavior."""
from contextlib import closing
import sqlite3
from .. import config

KEYS=('vibration_compensation','flow_calibration')
def db():
    c=sqlite3.connect(config.DATA_DIR/'anycubic_calibration.db',timeout=5)
    c.execute('CREATE TABLE IF NOT EXISTS preferences (serial TEXT, firmware TEXT, vibration INTEGER NOT NULL, flow INTEGER NOT NULL, PRIMARY KEY(serial,firmware))')
    return c

def read(identity):
    with closing(db()) as c:
        r=c.execute('SELECT vibration,flow FROM preferences WHERE serial=? AND firmware=?',identity).fetchone()
    return {k:bool(v) for k,v in zip(KEYS,r or (0,0))}

def write(identity,values):
    with closing(db()) as c,c:
        c.execute('INSERT OR REPLACE INTO preferences VALUES (?,?,?,?)',(*identity,*(int(values[k]) for k in KEYS)))
    return dict(values)
