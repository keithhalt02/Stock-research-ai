"""Private, opt-in daily chart history; no network or external dependencies."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
from contextlib import closing

WINDOWS=(7,30,90)

def connect(path):
    p=Path(path).expanduser()
    if not p.is_absolute() or p.suffix not in ('.db','.sqlite','.sqlite3'):
        raise ValueError('Configure an absolute SQLite file path outside the repository.')
    p=p.resolve()
    if p.is_relative_to(Path(__file__).resolve().parent):
        raise ValueError('History must be outside the source repository.')
    if not p.parent.is_dir():
        raise ValueError('History directory must already exist on a private persistent volume.')
    db=sqlite3.connect(str(p),timeout=5)
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript("""
        CREATE TABLE IF NOT EXISTS snapshots (
            source TEXT NOT NULL, day TEXT NOT NULL, observed TEXT NOT NULL,
            PRIMARY KEY(source,day)
        );
        CREATE TABLE IF NOT EXISTS ranks (
            source TEXT NOT NULL, day TEXT NOT NULL, item TEXT NOT NULL,
            rank INTEGER NOT NULL CHECK(rank BETWEEN 1 AND 50),
            PRIMARY KEY(source,day,item),
            FOREIGN KEY(source,day) REFERENCES snapshots(source,day) ON DELETE CASCADE
        );
    """)
    return db

def compare(path, source, rows, observed):
    """First successful observation per UTC day. Exact-day baselines only."""
    if not re.fullmatch(r'apple-us-free|keepa-us-[1-9][0-9]{0,14}',source):
        raise ValueError('Unsupported history source.')
    when=datetime.fromisoformat(observed.replace('Z','+00:00'))
    if when.tzinfo is None:
        raise ValueError('Timestamp requires timezone.')
    when=when.astimezone(timezone.utc)
    today=when.date()
    if today>datetime.now(timezone.utc).date():
        raise ValueError('Future snapshot.')
    clean={}
    for row in rows:
        item=str(row.get('id',''))
        rank=row.get('rank')
        valid_id=(bool(re.fullmatch(r'[0-9]{1,20}',item)) if source=='apple-us-free'
                  else bool(re.fullmatch(r'[A-Z0-9]{10}',item)))
        if valid_id and type(rank) is int and 1<=rank<=50:
            if item in clean or rank in clean.values():
                raise ValueError('Duplicate chart item or position.')
            clean[item]=rank
    if not clean:
        raise ValueError('No valid ranks; history unchanged.')
    day=today.isoformat()
    with closing(connect(path)) as db, db:
        db.execute('DELETE FROM snapshots WHERE day < ?',((today-timedelta(days=90)).isoformat(),))
        inserted=db.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?,?)',
                            (source,day,when.isoformat())).rowcount
        if inserted:
            db.executemany('INSERT INTO ranks VALUES (?,?,?,?)',
                           [(source,day,item,rank) for item,rank in clean.items()])
        current=dict(db.execute('SELECT item,rank FROM ranks WHERE source=? AND day=?',(source,day)))
        actual=db.execute('SELECT observed FROM snapshots WHERE source=? AND day=?',(source,day)).fetchone()[0]
        baselines={}
        for n in WINDOWS:
            prior=(today-timedelta(days=n)).isoformat()
            exists=db.execute('SELECT 1 FROM snapshots WHERE source=? AND day=?',(source,prior)).fetchone()
            baselines[n]=dict(db.execute('SELECT item,rank FROM ranks WHERE source=? AND day=?',(source,prior))) if exists else None
        total=db.execute('SELECT COUNT(*) FROM snapshots WHERE source=?',(source,)).fetchone()[0]
    result=[]
    for item,rank in sorted(current.items(),key=lambda pair:pair[1]):
        record={'id':item,'daily_rank':rank}
        for n,baseline in baselines.items():
            old=baseline.get(item) if baseline is not None else None
            record[f'gain_{n}d']=old-rank if old is not None else None
            record[f'baseline_{n}d']='missing scan' if baseline is None else ('not observed' if old is None else 'matched')
        result.append(record)
    return {'observed':actual,'saved_new_day':bool(inserted),'days_observed':total,'rows':result}
