"""Deterministic quote gate: AI criticism is not verified fact."""
import json
import re
import unicodedata

def normalize(text):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', text)).strip()

def validate_review(raw, excerpt):
    text=raw.strip()
    if text.startswith(chr(96)*3):
        match=re.fullmatch(r'\x60{3}(?:json)?\s*(.*?)\s*\x60{3}',text,re.S|re.I)
        if match: text=match.group(1)
    try:
        obj=json.loads(text)
    except (ValueError,TypeError):
        return 'Review rejected: invalid structured output. No criticism accepted.',False
    if not isinstance(obj,dict) or not isinstance(obj.get('issues'),list):
        return 'Review rejected: missing issues list. No criticism accepted.',False
    draft=normalize(excerpt)
    accepted=[]
    rejected=0
    seen=set()
    for item in obj['issues'][:5]:
        if not isinstance(item,dict):
            rejected+=1
            continue
        quote=item.get('quote')
        reason=item.get('reason')
        kind=item.get('category')
        if (not isinstance(quote,str) or not isinstance(reason,str) or
            not isinstance(kind,str) or kind not in ('possible error','missing evidence','ambiguity') or
            not 20<=len(normalize(quote))<=500 or not 1<=len(reason.strip())<=1200 or
            normalize(quote) not in draft or normalize(quote) in seen):
            rejected+=1
            continue
        seen.add(normalize(quote))
        accepted.append((kind,quote,reason))
    lines=['**Quote-checked AI review (criticisms are hypotheses, not verified corrections)**']
    if not accepted:
        lines.append('No draft-anchored criticisms accepted. This does not establish that the draft is accurate.')
    for i,(kind,quote,reason) in enumerate(accepted,1):
        lines.append(f'\n**{i}. {kind.title()}**\n\nDraft excerpt: {quote}\n\nReviewer concern: {reason}')
    if rejected:
        lines.append(f'\nRejected {rejected} issue(s): quote was absent, duplicated, too short, or malformed.')
    lines.append('\nQuote matching confirms only that the words occur in the draft; it does not validate the reviewer reasoning or external facts.')
    return '\n'.join(lines), bool(accepted) or not rejected
