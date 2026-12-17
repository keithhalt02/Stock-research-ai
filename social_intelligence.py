"""Offline social evidence analysis. No network, credentials or AI required."""
import csv
import io
import re
import unicodedata
from datetime import date, timedelta

MAX_ROWS = 5000
MAX_BYTES = 2_000_000
MAX_TEXT = 2000

RULES = {
    'Purchase intent': r"\b(?:where (?:can|do) i (?:buy|get)|want to buy|need (?:one|this)|take my money|going to (?:buy|order)|planning to (?:buy|order))\b",
    'Reported purchase': r"\b(?:i (?:just )?(?:bought|ordered|purchased)|just (?:bought|ordered|got mine)|i got mine)\b",
    'Reported repeat purchase': r"\b(?:bought (?:it |this )?again|ordered (?:it |this )?again|buying (?:it |this )?again|(?:my|our) (?:second|third|fourth) (?:one|order|purchase)|keep (?:buying|ordering))\b",
    'Reported shortage': r"\b(?:sold out|out of stock|backorder(?:ed)?|can.t find (?:it|this) anywhere)\b",
    'Reported restock': r"\b(?:back in stock|restocked|restock(?:ed)? today)\b",
    'Brand switching': r"\b(?:switched (?:from|to)|switching (?:from|to)|replaced my|never buying .{1,60} again)\b",
    'Negative / return': r"\b(?:returned|refund|broke|overpriced|not worth|disappointed|do not buy|don.t buy|won.t buy|never buying|not buying)\b",
}
AMBIGUOUS = re.compile(r"\b(?:never|not|didn.t|haven.t|hasn.t|don.t|won.t|if|wish|almost|might|would|could|supposedly|allegedly)\b|[?]", re.I)
CONTRAST = re.compile(r"\b(?:but|however|although|except)\b", re.I)
DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}(?:$|[T ])")

def normalize(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())

def classify(text):
    labels = []
    normalized = normalize(text).replace('’', "'")
    for label, pattern in RULES.items():
        if re.search(pattern, normalized, re.I):
            labels.append(label)
    # Conservative: don't count uncertain/negated positive claims as purchases.
    if AMBIGUOUS.search(normalized) or CONTRAST.search(normalized):
        labels = [x for x in labels if x not in (
            'Reported purchase', 'Reported repeat purchase', 'Reported shortage',
            'Reported restock', 'Brand switching')]
        labels.append('Ambiguous / needs review')
    return labels

def parse_date(value):
    value = str(value or '').strip()
    if not DATE_PREFIX.match(value):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None

def parse_csv(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('CSV exceeds 2 MB.')
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
    headers = reader.fieldnames or []
    fields = {h.strip().casefold(): h for h in headers if h}
    text_key = next((fields[k] for k in ('comment', 'text', 'comment_text') if k in fields), None)
    date_key = next((fields[k] for k in ('date', 'created_at', 'timestamp') if k in fields), None)
    if not text_key:
        raise ValueError('CSV needs a comment, text or comment_text column.')
    rows = []
    for row in reader:
        if len(rows) >= MAX_ROWS:
            raise ValueError('CSV exceeds 5,000 rows.')
        rows.append({'text': row.get(text_key) or '', 'date': (row.get(date_key) or '') if date_key else ''})
    return rows


def weekly_purchase_signals(unique_rows, as_of, comparable_sampling=False):
    """Four equal dated windows; sample shares, not sales or unique buyers."""
    weeks=[]
    for i in (3,2,1,0):
        end=as_of-timedelta(days=7*i)
        start=end-timedelta(days=6)
        selected=[row for row in unique_rows if row['date'] is not None and start<=row['date']<=end]
        n=len(selected)
        purchase=repeat=intent=negative=shortage=0
        for row in selected:
            labels=set(classify(row['text']))
            mixed=bool(labels & {'Negative / return','Ambiguous / needs review'})
            # A repeat purchase and a first purchase can overlap: count one text once.
            if not mixed:
                purchase+=bool(labels & {'Reported purchase','Reported repeat purchase'})
                repeat+='Reported repeat purchase' in labels
                shortage+='Reported shortage' in labels
            # A direct shopping question is an intent clue, not a completed purchase.
            clean=normalize(row['text']).replace('’',"'")
            shopping_question=(re.match(r'^where (?:can|do) i (?:buy|get)\b',clean)
                               and not AMBIGUOUS.search(clean.replace('?','')) and not CONTRAST.search(clean))
            intent+=bool('Purchase intent' in labels and (not mixed or shopping_question and 'Negative / return' not in labels))
            negative+='Negative / return' in labels
        def pct(x):
            return round(100*x/n,2) if n else None
        weeks.append(dict(start=start.isoformat(),end=end.isoformat(),sample_size=n,
                          purchase_count=purchase,purchase_pct=pct(purchase),
                          repeat_count=repeat,repeat_pct=pct(repeat),
                          intent_count=intent,intent_pct=pct(intent),
                          shortage_count=shortage,shortage_pct=pct(shortage),
                          negative_count=negative,negative_pct=pct(negative)))
    def pattern(metric):
        values=[w[metric+'_pct'] for w in weeks]
        if any(w['sample_size']<30 for w in weeks):
            return dict(status='Insufficient dated sample',changes_pp=[])
        if not comparable_sampling:
            return dict(status='Sampling comparability unconfirmed',changes_pp=[])
        changes=[round(b-a,2) for a,b in zip(values,values[1:])]
        if all(d>=2 for d in changes) and all(b-a>=1 for a,b in zip(changes,changes[1:])):
            status='Accelerating sample share'
        elif changes[-1]<=-2:
            status='Declining sample share'
        elif changes[-1]>=2 and changes[-1]<=changes[-2]-1:
            status='Growing but slowing sample share'
        elif changes[-1]>=2:
            status='Growing sample share; acceleration not established'
        else:
            status='Flat or mixed sample share'
        return dict(status=status,changes_pp=changes)
    return dict(weeks=weeks,comparable_sampling=bool(comparable_sampling),
                purchase=pattern('purchase'),repeat=pattern('repeat'),intent=pattern('intent'),
                limitation='Exploratory rule-based sample shares, not sales. Four complete seven-day periods, at least 30 deduplicated dated texts per week, and user-confirmed comparable sampling required for trend labels. Acceleration requires three gains of at least 2 percentage points, each at least 1 point larger than the previous gain. These are initial heuristic thresholds, not statistical significance. One comment is not one buyer; bots, ads, seasonality, selection and source mix may bias results.')

def render_weekly_signals(st, result):
    weekly=result.get('weekly_purchase_signals')
    if not weekly:
        return
    st.subheader('Four-week social demand signals')
    for label,key in [('Reported purchase or repeat purchase','purchase'),('Reported repeat purchase','repeat'),('Purchase intent','intent')]:
        st.write(label+': '+weekly[key]['status'])
        if weekly[key]['changes_pp']:
            st.caption('Weekly share changes: '+', '.join(f'{x:+.2f} pp' for x in weekly[key]['changes_pp']))
    st.dataframe(weekly['weeks'],hide_index=True)
    st.caption(weekly['limitation'])


def analyze(rows, as_of, comparable_sampling=False):
    if len(rows) > MAX_ROWS:
        raise ValueError('Maximum 5,000 rows.')
    if not isinstance(as_of, date):
        raise ValueError('Choose an analysis end date.')
    recent_start = as_of - timedelta(days=6)
    prior_start = as_of - timedelta(days=13)
    unique = {}
    empty = too_long = duplicates = 0
    for row in rows:
        text = str(row.get('text') or '').strip()
        if not text:
            empty += 1
            continue
        if len(text) > MAX_TEXT:
            too_long += 1
            continue
        key = normalize(text)
        day = parse_date(row.get('date'))
        if key in unique:
            duplicates += 1
            old = unique[key]['date']
            # Keep the earliest known occurrence, not the most recent repost.
            if day is not None and (old is None or day < old):
                unique[key] = {'text': text, 'date': day}
        else:
            unique[key] = {'text': text, 'date': day}
    groups = {k: [] for k in ('recent', 'prior', 'outside', 'undated')}
    for row in unique.values():
        day = row['date']
        group = ('undated' if day is None else 'recent' if recent_start <= day <= as_of
                 else 'prior' if prior_start <= day < recent_start else 'outside')
        groups[group].append(classify(row['text']))
    labels = list(RULES) + ['Ambiguous / needs review']
    def counts(items):
        return {label: sum(label in item for item in items) for label in labels}
    recent, prior = groups['recent'], groups['prior']
    rc, pc = counts(recent), counts(prior)
    all_labels = [item for group in groups.values() for item in group]
    comparisons = []
    for label in labels:
        r, p = rc[label], pc[label]
        # Do not report a change if either period has no sample.
        rp = round(100*r/len(recent), 2) if recent else None
        pp = round(100*p/len(prior), 2) if prior else None
        comparisons.append({'signal': label, 'recent_count': r, 'prior_count': p,
                            'recent_pct': rp, 'prior_pct': pp,
                            'change_pp': round(rp-pp, 2) if rp is not None and pp is not None else None})
    return {'input_rows': len(rows), 'unique_texts': len(unique), 'duplicates': duplicates,
            'blank_rows': empty, 'oversize_rows': too_long,
            'recent_start': recent_start.isoformat(), 'recent_end': as_of.isoformat(),
            'prior_start': prior_start.isoformat(), 'prior_end': (recent_start-timedelta(days=1)).isoformat(),
            'sample_sizes': {k: len(v) for k,v in groups.items()},
            'all_counts': counts(all_labels), 'comparison': comparisons,
            'weekly_purchase_signals': weekly_purchase_signals(list(unique.values()), as_of, comparable_sampling),
            'limitations': 'Unverified English-language keyword matches; labels overlap; exact normalized text deduplication across windows retains earliest known date. Not unique people, sales, representative demand, verified dates or ownership. Unknown dates excluded from time comparison. Sampling, ads, bots, sarcasm and source mix can distort results. Percentage changes describe this sample only.'}

def render(st, ticker_ok, safe_url, stamp):
    import json
    st.header('Social Intelligence')
    st.caption('Analyze comments you are permitted to use. No automated scraping, no API calls. Remove personal information before importing. Raw comments are not included in the research summary.')
    mode = st.radio('Input method', ['Paste comments', 'Import CSV'], key='social_mode', horizontal=True)
    rows = []
    with st.form('social_batch'):
        subject = st.text_input('Product or research lead', max_chars=150)
        ticker = st.text_input('Potential US ticker (optional; unverified)', max_chars=12).strip().upper()
        url = st.text_input('Original source or dataset URL (required to save)', max_chars=1000)
        region = st.text_input('Geography (if known)', max_chars=100)
        method = st.text_area('Sampling method / source mix (required to save)', max_chars=1000,
                              placeholder='How were comments selected? Which posts? Same method both weeks?')
        as_of = st.date_input('Last complete date of sample', value=date.today()-timedelta(days=1))
        comparable = st.checkbox('I used comparable source selection, geography and sampling methods for all four complete weeks.',value=False)
        if mode == 'Paste comments':
            pasted = st.text_area('One comment per line (undated)', max_chars=100000)
            upload = None
        else:
            pasted = ''
            st.caption('CSV columns: comment,date (YYYY-MM-DD or ISO timestamp). Date is optional. Other columns ignored.')
            upload = st.file_uploader('Comment CSV', type=['csv'], key='social_upload')
        submit = st.form_submit_button('Analyze sample', type='primary')
    if submit:
        st.session_state.pop('social_result', None)
        try:
            if ticker and not ticker_ok(ticker):
                raise ValueError('Invalid ticker format.')
            rows = parse_csv(upload.getvalue()) if upload else [{'text': x, 'date': ''} for x in pasted.splitlines()]
            if not rows:
                raise ValueError('Enter comments or upload a CSV.')
            if as_of >= date.today():
                raise ValueError('Choose a completed sample date before today.')
            result = analyze(rows, as_of, comparable_sampling=comparable)
            if not result['unique_texts']:
                raise ValueError('No usable comments.')
            st.session_state.social_result = {'ticker': ticker, 'subject': subject.strip(),
                'url': url.strip(), 'geography': region.strip(), 'sampling': method.strip(),
                'summary': result}
        except (ValueError, UnicodeError, csv.Error) as exc:
            st.error(str(exc))
    batch = st.session_state.get('social_result')
    if not batch:
        return
    r = batch['summary']
    st.subheader(batch['subject'] or 'Comment sample')
    st.caption('Results reflect the last analyzed submission, not unsaved edits above.')
    a,b,c = st.columns(3)
    a.metric('Unique texts', r['unique_texts'])
    b.metric('Duplicates removed', r['duplicates'])
    c.metric('Undated texts', r['sample_sizes']['undated'])
    st.caption(f"Blank rows: {r['blank_rows']} | Over 2,000 characters (excluded): {r['oversize_rows']}")
    st.dataframe([{'Signal': k, 'Matching texts': v} for k,v in r['all_counts'].items()], hide_index=True)
    st.caption(f"Recent: {r['recent_start']} to {r['recent_end']} (n={r['sample_sizes']['recent']}); prior: {r['prior_start']} to {r['prior_end']} (n={r['sample_sizes']['prior']}); outside windows: {r['sample_sizes']['outside']}.")
    if not r['sample_sizes']['recent'] or not r['sample_sizes']['prior']:
        st.info('Both dated windows need data to calculate a change.')
    else:
        if min(r['sample_sizes']['recent'], r['sample_sizes']['prior']) < 30:
            st.warning('Small samples: changes are especially unstable (fewer than 30 unique texts in at least one window).')
        st.dataframe(r['comparison'], hide_index=True)
    render_weekly_signals(st, r)
    st.warning(r['limitations'])
    st.download_button('Download aggregate research summary', json.dumps(batch, indent=2),
                       file_name='social_summary.json', mime='application/json')
    if st.button('Save aggregate to evidence ledger'):
        if not batch['subject'] or not batch['sampling'] or not safe_url(batch['url']):
            st.error('Provide a product, sampling notes and valid source URL, then analyze again.')
        else:
            body = json.dumps({'sampling': batch['sampling'], 'summary': r}, ensure_ascii=False)
            entry = {'ticker': batch['ticker'], 'subject': batch['subject'], 'url': batch['url'],
                     'observed_date': r['prior_start']+' to '+r['recent_end']+' (undated/outside excluded from comparison)',
                     'geography': batch['geography'], 'source_type': 'Social comment aggregate',
                     'effect': 'Unclear', 'text': body, 'unique_lines': r['unique_texts'],
                     'heuristic_counts': r['all_counts'], 'recorded': stamp()}
            if any(x.get('text') == body and x.get('url') == batch['url'] and x.get('ticker') == batch['ticker'] and x.get('subject') == batch['subject'] for x in st.session_state.evidence):
                st.info('This summary is already in the ledger.')
            else:
                st.session_state.evidence.append(entry)
                st.success('Saved aggregate to Evidence and independent AI review. Export your private backup to keep it.')
