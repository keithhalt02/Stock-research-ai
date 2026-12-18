"""Personal aggregate scan journal; not a measure of sales or demand growth."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from contextlib import closing
from rank_history import connect

GROUPS=("demand","supply","risk","watch")
LIMIT=90
MAX_RECORDS=360

def scope_key(categories,keyword):
    return sha256(json.dumps([sorted(set(categories)),keyword.strip().casefold()],ensure_ascii=False).encode()).hexdigest()

def day_of(when):
    dt=datetime.fromisoformat(when.replace("Z","+00:00"))
    if dt.tzinfo is None: raise ValueError("Timestamp must have timezone")
    return dt.astimezone(timezone.utc).date()

def snapshot(result,scope,complete):
    topics={}
    for group in GROUPS[:3]:
        for lead in result.get("research_groups",{}).get(group,[])[:25]:
            topic=" ".join(str(lead.get("topic","")).split())[:120]
            if topic:
                topics[topic.casefold()]={"topic":topic,"group":group,"headline_count":len({
                    e.get("url") for k,rows in lead.get("evidence",{}).items()
                    if "headline" in k.lower() or "news" in k.lower()
                    for e in rows if e.get("url")})}
    return dict(day=day_of(result["retrieved_utc"]).isoformat(),scope=scope,complete=bool(complete),
                headline_count=len(result.get("news",[])),topics=list(topics.values()))

def validate(rows,today):
    if not isinstance(rows,list) or len(rows)>MAX_RECORDS: raise ValueError("Invalid journal size")
    clean={}
    for row in rows:
        if not isinstance(row,dict) or not re.fullmatch(r"[a-f0-9]{64}",str(row.get("scope",""))):
            raise ValueError("Invalid journal scope")
        day=date.fromisoformat(row["day"])
        if day>today: raise ValueError("Future journal date")
        if type(row.get("complete")) is not bool or type(row.get("headline_count")) is not int or not 0<=row["headline_count"]<=200:
            raise ValueError("Invalid coverage or count")
        topics=row.get("topics")
        if not isinstance(topics,list) or len(topics)>75: raise ValueError("Invalid topics")
        output=[]
        for t in topics:
            if (not isinstance(t,dict) or not isinstance(t.get("topic"),str) or not 1<=len(t["topic"])<=120
                or t.get("group") not in GROUPS[:3] or type(t.get("headline_count")) is not int
                or not 0<=t["headline_count"]<=200):
                raise ValueError("Invalid topic")
            output.append({k:t[k] for k in ("topic","group","headline_count")})
        if day>=today-timedelta(days=LIMIT-1):
            key=(row["scope"],day.isoformat())
            item=dict(day=day.isoformat(),scope=row["scope"],complete=row["complete"],
                      headline_count=row["headline_count"],topics=output)
            # Preserve first complete daily scan; replace incomplete with complete.
            if key not in clean or (not clean[key]["complete"] and item["complete"]):
                clean[key]=item
    return sorted(clean.values(),key=lambda x:x["day"])[-MAX_RECORDS:]

def load_backup(data,today):
    if len(data)>2_000_000: raise ValueError("Journal too large")
    payload=json.loads(data)
    if not isinstance(payload,dict) or payload.get("schema")!="scan-journal-v1":
        raise ValueError("Unsupported journal format")
    return validate(payload.get("records"),today)

def backup(rows):
    return json.dumps(dict(schema="scan-journal-v1",records=rows),ensure_ascii=False,indent=2)

def record(rows,item,today):
    return validate(validate(rows,today)+[item],today) if len(rows)<MAX_RECORDS else validate(validate(rows,today)[1:]+[item],today)

def disk_record(path,item,today):
    """Only called when private persistence and source permission are configured."""
    with closing(connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS scan_journal (scope TEXT, day TEXT, payload TEXT NOT NULL, PRIMARY KEY(scope,day))")
        db.execute("DELETE FROM scan_journal WHERE day < ?",((today-timedelta(days=LIMIT-1)).isoformat(),))
        previous=db.execute("SELECT payload FROM scan_journal WHERE scope=? AND day=?",(item["scope"],item["day"])).fetchone()
        if not previous or (not json.loads(previous[0])["complete"] and item["complete"]):
            db.execute("INSERT OR REPLACE INTO scan_journal VALUES (?,?,?)",(item["scope"],item["day"],json.dumps(item)))
        db.execute("DELETE FROM scan_journal WHERE rowid IN (SELECT rowid FROM scan_journal ORDER BY day DESC,rowid DESC LIMIT -1 OFFSET 360)")
        rows=[json.loads(r[0]) for r in db.execute("SELECT payload FROM scan_journal ORDER BY day,rowid")]
        return validate(rows,today)

def summary(rows,item,today):
    matching=[r for r in rows if r["scope"]==item["scope"]]
    current=next((r for r in matching if r["day"]==today.isoformat()),item)
    by_day={r["day"]:r for r in matching}
    changes=[]
    prior=by_day.get((today-timedelta(days=7)).isoformat())
    if current["complete"] and prior and prior["complete"]:
        old={t["topic"].casefold():t for t in prior["topics"]}
        for t in current["topics"]:
            match=old.get(t["topic"].casefold())
            if match and match["group"]==t["group"]:
                changes.append(dict(topic=t["topic"],group=t["group"],observed_headlines=t["headline_count"],
                                    change_vs_7d=t["headline_count"]-match["headline_count"]))
    return dict(days_observed=len(matching),complete_days=sum(r["complete"] for r in matching),
                current_day=current["day"],current_complete=current["complete"],
                prior_7d_available=bool(prior and prior["complete"] and current["complete"]),
                matched_topic_changes=changes,
                limitation="First complete scan per UTC day and identical query scope; counts of observed matching headlines, not sales or exhaustive volume. Unobserved topics and incomplete scans are not zero.")
