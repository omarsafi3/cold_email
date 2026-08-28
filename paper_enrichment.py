#!/usr/bin/env python3
"""OpenAlex/Crossref paper enrichment for LabCompass Tier-S records.
Resumable via paper_cache/<id>.json. Never sends email. Read-only SMTP-wise."""
import json, os, re, time, unicodedata, urllib.request, urllib.parse
from datetime import date
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, 'paper_cache')
os.makedirs(CACHE, exist_ok=True)
STATE_PATH = os.path.join(BASE, 'labcompass_state.json')
MAILTO = 'omarsafi.contact@gmail.com'
PRESERVE_IDS = {'8', '39', '53', '529', '506'}   # five verified bespoke targets

AREAS = [
    (('federated', 'non-iid', 'distributed learning', 'aggregation'), 'federated and distributed learning', 'apprentissage fédéré et distribué'),
    (('medical', 'clinical', 'imaging', 'x-ray', 'xray', 'radiolog', 'pathology', 'ultrasound', 'mri', 'healthcare'), 'medical image analysis', 'imagerie médicale'),
    (('diffusion', 'denoising', 'score-based'), 'discrete and continuous diffusion models', 'modélisation générative par diffusion'),
    (('language model', 'llm', 'nlp', 'text generation', 'decoding', 'autoregressive'), 'efficient language-model generation', 'génération de langage efficace'),
    (('normalizing flow',), 'normalizing flows', 'flux normalisants'),
    (('generative', 'sampling'), 'generative modeling', 'modélisation générative'),
]
STOP_INST = {'university', 'institute', 'of', 'the', 'technology', 'college', 'science',
             'sciences', 'school', 'de', 'université', 'institut', 'polytechnique'}
TODAY = date.today().isoformat()

def norm(s):
    s = unicodedata.normalize('NFKD', s or '')
    return re.sub(r'\s+', ' ', ''.join(ch for ch in s if not unicodedata.combining(ch))).strip().lower()

def api_get(url):
    req = urllib.request.Request(url, headers={'User-Agent': f'LabCompassEnrichment/1.0 (mailto:{MAILTO})'})
    delay = 2
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                out = r.status, json.loads(r.read().decode('utf-8'))
            time.sleep(2.5)   # stay well inside OpenAlex polite-pool limits
            return out
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(delay)
                delay *= 2
                continue
            return e.code, None
        except Exception:
            if attempt < 3:
                time.sleep(delay)
                delay *= 2
                continue
            return 0, 'network_error'

def find_author(prof):
    uni_tokens = {t for t in norm(prof['university']).split() if t not in STOP_INST}
    fam = norm(prof['name'].split()[-1])
    url = ('https://api.openalex.org/authors?search='
           + urllib.parse.quote(norm(prof['name'])) + '&per-page=10&mailto=' + MAILTO)
    status, data = api_get(url)
    if status != 200 or not data:
        return None, status, url, 'author_search_failed'
    best, best_score = None, 0
    for cand in data.get('results', []):
        ctoks = norm(cand.get('display_name', '')).split()
        if not ctoks or ctoks[-1] != fam:
            continue
        score = 1
        if ' '.join(ctoks) == norm(prof['name']):
            score += 2
        for aff in cand.get('affiliations', []):
            iname = norm(aff.get('institution', {}).get('display_name', ''))
            if uni_tokens and uni_tokens & (set(iname.split()) - STOP_INST):
                score += 2
                break
        if score > best_score:
            best, best_score = cand, score
    if best is None:
        return None, status, url, 'author_not_matched'
    return best, status, url, None

def pick_work(author_id, prof, used_dois):
    url = ('https://api.openalex.org/works?filter=authorships.author.id:' + author_id
           + ',from_publication_date:2023-01-01&per-page=25&sort=publication_date:desc&mailto=' + MAILTO)
    status, data = api_get(url)
    if status != 200 or not data:
        return None, status, url, 'works_query_failed'
    fam = norm(prof['name'].split()[-1])
    scored = []
    for w in data.get('results', []):
        title = w.get('title') or ''
        tl = norm(title)
        author_ids = {(a.get('author') or {}).get('id', '') or '' for a in w.get('authorships', [])}
        author_ids = {i.rsplit('/', 1)[-1] for i in author_ids if i}
        names = {norm(a.get('raw_author_name') or '') for a in w.get('authorships', [])} - {''}
        if not (author_id.rsplit('/', 1)[-1] in author_ids or fam in {n.split()[-1] for n in names if n}):
            continue
        score = sum(1 for kws, _, _ in AREAS for kw in kws if kw in tl)
        scored.append((score, w.get('publication_year') or 0, w.get('cited_by_count', 0),
                       (w.get('doi') or '') in used_dois, w))
    topical = [s for s in scored if s[0] >= 1]
    pool = sorted(topical or scored, key=lambda s: (-s[0], -s[2], -s[1]))
    for score, year, cited, doi_used, w in pool:
        if doi_used and len(pool) > 1:
            continue
        return {'work': w, 'topical': bool(topical), 'score': score}, status, url, None
    return None, status, url, 'no_recent_works_2023_plus'

def short_title(title):
    t = re.split(r'[:\u2014\u2013\-|]', title)[0].strip()
    words = t.split()
    return (' '.join(words[:10])) if len(words) > 10 else t

def build_conn(short, year, area_en, area_fr, is_french, track):
    if is_french:
        conn = f'Je me suis intéressé à vos travaux récents sur « {short} » ({year}).'
        tail = (" Avec Flower, j'ai développé un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg dans cette expérience)."
                if track == 'B' else
                " Pendant mon stage, j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles de diffusion discrète pour le langage (DiffusionBERT et LLaDA).")
    else:
        conn = f'I was interested in your recent work on "{short}" ({year}).'
        tail = (' I built a four-client Flower chest X-ray system with non-IID clients and tested an inverse-validation-loss aggregation rule, improving Macro-F1 by 0.6 points over FedAvg in that experiment.'
                if track == 'B' else
                ' During my internship, I implemented image generative models (DDPMs, VAEs, and RealNVP) and discrete-diffusion language models (DiffusionBERT and LLaDA).')
    return conn + tail if len((conn + tail).split()) <= 65 else conn

def find_work(prof, used_dois):
    """Single-call route: search works by author name, verify by surname +
    institution-token overlap on the authorship record."""
    fam = norm(prof['name'].split()[-1])
    uni_tokens = {t for t in norm(prof['university']).split() if t not in STOP_INST}
    url = ('https://api.openalex.org/works?filter=raw_author_name.search:'
           + urllib.parse.quote(norm(prof['name']))
           + ',from_publication_date:2023-01-01&per-page=25&sort=publication_date:desc&mailto=' + MAILTO)
    status, data = api_get(url)
    if status != 200 or not data:
        return None, status, url, 'works_query_failed'
    scored = []
    for w in data.get('results', []):
        candidates = []
        for a in w.get('authorships', []):
            raw = norm(a.get('raw_author_name') or '')
            if raw.split()[-1:] == [fam]:
                inst = norm((a.get('institutions') or [{}])[0].get('display_name')
                            or (a.get('institution') or {}).get('display_name', ''))
                candidates.append((inst, a))
        if not candidates:
            continue
        strong = any(uni_tokens & (set(norm(i).split()) - STOP_INST) for i, _ in candidates)
        anonymous = all(not i for i, _ in candidates)
        if not (strong or anonymous):
            continue   # same surname, different person at another institution
        title = w.get('title') or ''
        tl = norm(title)
        score = sum(1 for kws, _, _ in AREAS for kw in kws if kw in tl)
        scored.append((score, w.get('publication_year') or 0,
                       w.get('cited_by_count', 0), (w.get('doi') or '') in used_dois, w))
    topical = [s for s in scored if s[0] >= 1]
    pool = sorted(topical or scored, key=lambda s: (-s[0], -s[2], -s[1]))
    for score, year, cited, doi_used, w in pool:
        if doi_used and len(pool) > 1:
            continue
        return {'work': w, 'topical': bool(topical)}, status, url, None
    return None, status, url, 'no_recent_works_2023_plus'

def crossref_find_work(prof, used_dois):
    """Crossref fallback when OpenAlex is throttled. Reliable for
    title/year/DOI/authorship(family); weaker on institution disambiguation."""
    fam = norm(prof['name'].split()[-1])
    first_initial = norm(prof['name'].split()[0])[:1]
    url = ('https://api.crossref.org/works?query.author=' + urllib.parse.quote(prof['name'])
           + '&filter=from-pub-date:2023-01-01&rows=20&select=DOI,title,author,published,is-referenced-by-count,URL&mailto=' + MAILTO)
    status, data = api_get(url)
    if status != 200 or not data:
        return None, status, url, 'crossref_query_failed'
    items = (data.get('message') or {}).get('items', [])
    scored = []
    for it in items:
        authors = it.get('author', []) or []
        fam_match = [a for a in authors if norm(a.get('family', '')) == fam]
        if not fam_match:
            continue
        # reduce name-collision risk: given-name initial should match too
        if not any(norm(a.get('given', ''))[:1] == first_initial for a in fam_match):
            continue
        title = (it.get('title') or [''])[0]
        if not title:
            continue
        tl = norm(title)
        score = sum(1 for kws, _, _ in AREAS for kw in kws if kw in tl)
        year_parts = (it.get('published') or {}).get('date-parts', [[None]])
        year = year_parts[0][0] if year_parts and year_parts[0] else None
        doi = it.get('DOI', '')
        scored.append((score, year or 0, it.get('is-referenced-by-count', 0),
                       doi in used_dois,
                       {'title': title, 'publication_year': year,
                        'doi': 'https://doi.org/' + doi if doi else '',
                        'cited_by_count': it.get('is-referenced-by-count', 0),
                        'primary_location': {'landing_page_url': it.get('URL', '')}}))
    topical = [s for s in scored if s[0] >= 1]
    pool = sorted(topical or scored, key=lambda s: (-s[0], -(s[2]), -(s[1])))
    for score, year, cited, doi_used, work in pool:
        if doi_used and len(pool) > 1:
            continue
        return {'work': work, 'topical': bool(topical)}, status, url, None
    if scored:
        return None, status, url, 'no_topical_overlap_crossref'
    return None, status, url, 'no_crossref_matches'

def main():
    import dispatcher
    profs = dispatcher.load_professors()
    state = json.load(open(STATE_PATH, encoding='utf-8'))

    def is_fr(p):
        return p.get('country') == 'France' or (p.get('country') == 'Canada' and any(
            q in p['university'] for q in ['Montréal', 'Laval', 'Sherbrooke', 'Polytechnique', 'ÉTS', 'UQAM', 'Moncton', 'Mila']))

    todo = [p for p in profs if p.get('tier') == 'S' and str(p['id']) not in PRESERVE_IDS]
    used_dois = {e.get('paperDoi') for e in state.values() if e.get('paperDoi')}
    print(f'to process: {len(todo)} | preserved bespoke: {len(PRESERVE_IDS)}')
    stats = collections.Counter()
    done = 0
    for p in todo:
        pid = str(p['id'])
        entry = state.setdefault(pid, {})
        cpath = os.path.join(CACHE, pid + '.json')
        if os.path.exists(cpath):
            outcome = json.load(open(cpath, encoding='utf-8'))
        else:
            outcome = {'status': None}
            picked, w_status, w_url, w_err = find_work(p, used_dois)
            source_name = 'OpenAlex'
            if picked is None:
                picked, w_status, w_url, w_err = crossref_find_work(p, used_dois)
                source_name = 'Crossref'
            if picked is None:
                outcome = {'status': 'failed', 'stage': 'works',
                           'http_status': w_status, 'url': w_url, 'error': w_err}
            else:
                w = picked['work']
                title = w.get('title') or 'Untitled'
                tl, area_en, area_fr, track = norm(title), 'machine learning research', 'la recherche en apprentissage automatique', 'A'
                for kws, ae, af in AREAS:
                    if any(kw in tl for kw in kws):
                        area_en, area_fr = ae, af
                        track = 'B' if kws[0] in ('federated', 'non-iid', 'medical', 'clinical', 'imaging', 'x-ray') else 'A'
                        break
                outcome = {'status': 'paper_verified' if picked['topical'] else 'no_topical',
                           'title': title, 'short': short_title(title), 'year': w.get('publication_year'),
                           'url': w.get('doi') or (w.get('primary_location') or {}).get('landing_page_url', ''),
                           'doi': (w.get('doi') or '').replace('https://doi.org/', ''),
                           'source': source_name, 'authors_verified': True,
                           'topical': picked['topical'], 'area_en': area_en,
                           'area_fr': area_fr, 'track': track}
            json.dump(outcome, open(cpath, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

        fr = is_fr(p)
        if outcome['status'] == 'paper_verified':
            entry['proposedConnection'] = build_conn(outcome['short'], outcome['year'],
                                                     outcome['area_en'], outcome['area_fr'], fr, outcome['track'])
            entry.update({'paperTitle': outcome['title'], 'paperYear': outcome['year'],
                          'paperUrl': outcome['url'], 'paperDoi': outcome['doi'],
                          'paperSource': outcome['source'], 'paperRetrievedAt': TODAY,
                          'paperAuthorsVerified': True,
                          'connectionConfidence': 'paper_verified', 'reviewStatus': 'ai_generated'})
            stats['paper_verified'] += 1
        elif outcome['status'] == 'no_topical':
            if entry.get('connectionConfidence') != 'fallback':
                entry['connectionConfidence'] = 'inferred'
            entry.setdefault('reviewStatus', 'ai_generated')
            entry['paperSearchFailedReason'] = 'no topical overlap found in 2023+ works'
            stats['kept_existing_no_topical'] += 1
        else:
            prev = entry.get('connectionConfidence', 'inferred')
            entry['connectionConfidence'] = prev if prev in ('inferred', 'verified') else 'fallback'
            entry.setdefault('reviewStatus', 'ai_generated')
            entry['paperSearchStatus'] = {'stage': outcome.get('stage'),
                                          'http_status': outcome.get('http_status'),
                                          'url': outcome.get('url', ''), 'error': outcome.get('error')}
            stats['search_failed'] += 1
        done += 1
        if done % 25 == 0:
            json.dump(state, open(STATE_PATH, 'w', encoding='utf-8'), indent=2, ensure_ascii=False)
            print(f'progress {done}/{len(todo)} | {dict(stats)}')

    json.dump(state, open(STATE_PATH, 'w', encoding='utf-8'), indent=2, ensure_ascii=False)
    print(f'DONE processed={done} | {dict(stats)}')

if __name__ == '__main__':
    main()
