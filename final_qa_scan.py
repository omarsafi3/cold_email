import json, re, collections
import dispatcher
profs = dispatcher.load_professors()
state = json.load(open('labcompass_state.json', encoding='utf-8'))
tier_s = [p for p in profs if p.get('tier') == 'S']
def is_fr(p):
    return p.get('country') == 'France' or (p.get('country') == 'Canada' and any(q in p['university'] for q in ['Montréal','Laval','Sherbrooke','Polytechnique','ÉTS','UQAM','Moncton','Mila']))
conf = collections.Counter(); words = []; issues = collections.Counter(); samples = {}
conns = collections.Counter(); papers = collections.Counter()
for p in tier_s:
    e = state.get(str(p['id']), {})
    conf[e.get('connectionConfidence', 'MISSING')] += 1
    conn = e.get('proposedConnection', '')
    conns[conn] += 1
    if re.search(r'\b(meeting|zoom|call )\b|VRP', conn, re.I): issues['banned_term_in_conn'] += 1
    if re.search(r'scholarship|bourse', conn, re.I): issues['scholarship_in_conn'] += 1
    if ('90.4' in conn or '90,4' in conn) and re.search(r'federated|fédéré|non-IID', conn, re.I):
        issues['metric_90.4_with_federated'] += 1; samples.setdefault('metric', p['name'])
    if e.get('paperTitle'): papers[(e['paperTitle'], e.get('paperYear'))] += 1
    pe = dispatcher.enrich_professor(p, state)
    fr = is_fr(p)
    for v in range(3):
        body = dispatcher.format_email_content(pe, variant_idx=v)[1]
        wc = len(body.split()); words.append(wc)
        if wc > 145: issues['over_145_words'] += 1; samples.setdefault('overflow', f"{p['name']} v{v}: {wc}")
        if fr and not re.search(r'[éèêàçûô]|Vos |Votre |Je |CV joint', body): issues['fr_english_body'] += 1; samples.setdefault('lang_fr', p['name'])
        if not fr and re.search(r'Madame, Monsieur|Bien cordialement|Vos travaux', body): issues['en_french_body'] += 1; samples.setdefault('lang_en', p['name'])
        if re.search(r'\b(meeting|Zoom)\b|VRP', body, re.I): issues['meeting_or_vrp'] += 1
        if re.search(r'scholarship|bourse', body, re.I): issues['scholarship_in_email'] += 1
honorific = re.compile(r'^(?:highly[ -]cited|frontier|world[- ]?renowned|award[- ]winning|distinguished|leading|renowned)?\s*(?:\w+\s+){0,2}?(?:leader|expert|pioneer|authority|figure|founder|researcher|chair|fellow)s?\s*(?:in|of|at)\b', re.I)
topic_re = re.compile(r'(?:work on|travaux en|travaux sur|recent work on) (.+?) (?:connects|aligns|relates|rejoignent)')
for p in tier_s:
    e = state.get(str(p['id']), {})
    conn = e.get('proposedConnection', '')
    m = topic_re.search(conn)
    if m and honorific.match(m.group(1).strip()): issues['honorific_leak_conn'] += 1; samples.setdefault('hon', p['name'])
print('=== TIER-S PAPER ENRICHMENT FINAL QA ===')
print('records:', len(tier_s))
print('confidence:', dict(conf))
print('word-count range (full emails):', min(words), '-', max(words))
print('duplicate connections:', sum(1 for v in conns.values() if v > 1))
print('unique papers cited:', len(papers))
multi = {k: v for k, v in papers.items() if v > 1}
print('papers shared across professors:', len(multi), dict(list(multi.items())[:5]))
print('issues:', dict(issues) or 'NONE')
for k, s in samples.items(): print('sample', k, ':', s)
with_paper = sum(1 for p in tier_s if state.get(str(p['id']), {}).get('paperTitle'))
print('records with paper metadata:', with_paper, '/', len(tier_s))
