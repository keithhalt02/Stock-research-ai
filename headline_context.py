"""Conservative headline parsing. Unknown subjects remain unresolved; no AI or paid API."""
import re
import unicodedata
from trend_leads import phrase, valid_term

GENERIC = set("stock stocks shortage shortages sales demand product products item items brand brands company companies recall recalls supply still hasnt has not nationwide global april 2027 collection popular viral".split())
BAD = re.compile(r"\b(?:hasn't|haven't|hadn't|isn't|aren't|didn't|doesn't|announces?|exacerbates?|faces?|targets?|still|not|never|nationwide|looms|class i|could|might)\b",re.I)
NO_DEMAND = re.compile(r"\b(?:has not|have not|had not|did not|does not|is not|are not|not|never|no longer|denies|no evidence of|hasn't|haven't|hadn't|didn't|doesn't|isn't|aren't|wasn't|weren't|won't)\b(?:[\s\w-]{0,35})\b(?:sold out|sell out|sells out|selling out|out of stock|stockouts?|sales (?:jump|surge|rise)|shortage)\b",re.I)
QUANTIFIED = re.compile(r"\b(?:sells?|sold)\s+(?:[\d,.]+\s*(?:million|thousand)?\s+units|every\s+\d+\s+(?:seconds?|minutes?))\b",re.I)
DEMAND = re.compile(r"\b(?:in high demand|high demand|demand (?:surges?|soars?|jumps?|rises?|spikes?)|sales (?:jump(?:s|ed)?|surge[sd]?|soar[sd]?|rise[sn]?|rose|spike[sd]?)|sold out|sells out|selling out|out of stock|stockouts?|record sales|repeat purchases)\b",re.I)
POLITICAL_SPORT = re.compile(r"\b(?:senator|election results|political rally|club standings|match score|signing|high school|beauty pageant|holiday photos|viral package video|viral (?:video|clip) (?:shows|claims))\b|\bvs\.?\s",re.I)
FORECAST = re.compile(r"\b(?:could|might|may|forecast|expected to|looms|fear of|fears of|risk of)\b",re.I)

def clean_title(title, publisher=""):
    title=unicodedata.normalize("NFKC",str(title)).replace("’","'").replace("‘","'")
    publisher=unicodedata.normalize("NFKC",str(publisher)).replace("’","'").replace("‘","'")
    suffix=" - "+publisher
    if publisher and title.casefold().endswith(suffix.casefold()):
        return title[:-len(suffix)].strip()
    return title.strip()

def good_subject(label):
    p=phrase(label)
    if not (valid_term(p) or 8<=len(p.split())<=10 and len(p)<=80 and any(c.isalpha() for c in p)) or p in GENERIC or BAD.search(label):
        return False
    if re.fullmatch(r"(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{4}",p):
        return False
    return not all(w in GENERIC or w.isdigit() for w in p.split())

def subjects(title):
    """Explicit grammar only. Return zero or more unverified named leads."""
    t=clean_title(title)
    out=[]
    def add(s):
        s=re.sub(r"^(?:the|a|an|global|viral)\s+","",s.strip(" '\"“”.,:;–—"),flags=re.I)
        if good_subject(s) and phrase(s) not in {phrase(x) for x in out}:
            out.append(s)
    # Distinct named issuer/brand before commercial predicate.
    m=re.match(r"^(.{3,75}?)\s+(?:sales\s+(?:jump|surge|soar|rise|rose|fell|fall|drop|decline)|(?:are|is)\s+in high demand|sells?\s+[\d,]+|sold\s+[\d,]+|(?:has|have)\s+sold out|sold out|sells out|recalls?\s+)",t,re.I)
    if m:
        add(m.group(1).split(",")[0])
    # Named brand followed by an appositive description and measured sales.
    m=re.match(r"^([^,]{3,45}),[^;]{0,150}?\b(?:sells?|sold)\s+[\d,.]+\s+units\b",t,re.I)
    if m: add(m.group(1))
    # Explicit product driving an issuer's sales.
    m=re.search(r"\bas (?:viral\s+)?(.{4,55}?)\s+(?:draw|drive|fuel|boost|lift|attract)\w*\b",t,re.I)
    if m: add(m.group(1))
    # Restock with named subject, including a later sold-out update.
    m=re.match(r"^(.{3,80}?)\s+(?:are|is)\s+back in stock\b",t,re.I)
    if m: add(m.group(1))
    # Shortage of an explicit object, rather than the preceding verb phrase.
    m=re.search(r"\bshortage of ([\w][\w -]{3,60}?)(?=\s+(?:slows|raises|pushes|hits|threatens|as|in|amid|due)\b|[,:;.!?]|$)",t,re.I)
    if m: add(m.group(1))
    # Simple noun before shortage / recall / sellout; do not force a parse.
    if not out:
        m=re.search(r"([\w][\w&.'-]*(?:\s+[\w&.'-]+){0,3})\s+(?:shortages?|recalls?|sold out|sells out)\b",t,re.I)
        if m:
            s=re.split(r"\b(?:of|for|in|on|as|and|after|amid|with|why|how|new|is|are|has|have|faces|facing|warns|about|over|to)\b",m.group(1),flags=re.I)[-1].strip()
            add(s)
    return out
