#!/usr/bin/env python3
"""Second-pass quality correction over Tier-S paper-enriched records.
Non-destructive by default: previews changes unless --apply is specified.
"""
import argparse
import collections
from datetime import date
import json
import os
import re
import dispatcher

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, 'labcompass_state.json')

PRESERVE_CONN = {
    'Siva Reddy', 'Vered Shwartz', 'Chris J. Maddison',
    'Alison Noble', 'Daniel Rueckert',
    'Doina Precup', 'Tal Arbel', 'Xue (Steve) Liu',
    'Jean-Christophe Pesquet', 'Piotr Sankowski'
}

OMAR_AREAS = [
    (('federated', 'non-iid', 'distributed learning', 'aggregation', 'fedavg'),
     'federated and distributed learning', 'apprentissage fédéré et distribué'),
    (('medical', 'clinical', 'imaging', 'x-ray', 'xray', 'radiolog', 'pathology', 'ultrasound', 'mri', 'healthcare', 'biomedical'),
     'medical image analysis', 'imagerie médicale'),
    (('diffusion', 'denoising', 'score-based', 'generative'),
     'generative and diffusion modeling', 'modélisation générative et par diffusion'),
    (('language model', 'llm', 'nlp', 'text generation', 'decoding', 'autoregressive', 'speech'),
     'efficient language-model generation', 'génération de langage efficace'),
    (('normalizing flow', 'flow'),
     'normalizing flows', 'flux normalisants'),
]

STOP = {'a', 'an', 'the', 'this', 'its', 'their', 'our', 'on', 'of', 'for', 'with',
        'via', 'toward', 'towards', 'using', 'use', 'based', 'and', 'or', 'in',
        'to', 'by', 'from', 'at', 'is', 'are', 'can', 'we', 'how', 'what', 'do'}

def is_fr(p):
    return p.get('country') == 'France' or (p.get('country') == 'Canada' and any(
        q in p['university'] for q in ['Montréal', 'Laval', 'Sherbrooke', 'Polytechnique', 'ÉTS', 'UQAM', 'Moncton', 'Mila']))

def content_tokens(text):
    return {w.lower() for w in re.findall(r"[A-Za-z][\w'-]{2,}", text or '')
            if w.lower() not in STOP and not w.isdigit()}

def topic_phrase(title):
    """Natural topic phrase from the FULL title: no arbitrary prefix cuts or dangling prepositions."""
    main = re.split(r'[:\u2014\u2013]', title)[0].strip()
    words = re.findall(r"[\w][\w'-]*", main)
    while words and words[0].lower() in STOP:
        words = words[1:]
    if len(words) > 12:
        words = words[:12]
    while words and words[-1].lower() in STOP:
        words = words[:-1]
    phrase = ' '.join(words)
    first = phrase.split()[0] if phrase else ''
    if first.isupper() and len(first) > 1 and any(c.islower() for c in first):
        pass  # acronym, keep
    elif first[:1].isupper() and phrase[1:2].islower() and first.lower() in STOP.union(
            {'multi', 'score', 'self', 'deep', 'robust', 'dual', 'global'}):
        phrase = phrase[0].lower() + phrase[1:]
    return phrase.rstrip('.,;:')

def match_track_tail(title_lower):
    tl = title_lower
    if any(k in tl for k in ['federated', 'non-iid', 'distributed']):
        return 'B'
    if any(k in tl for k in ['medical', 'clinical', 'imaging', 'x-ray', 'radiolog', 'healthcare', 'biomedical', 'ultrasound']):
        return 'B'
    return 'A'

def run_qc(apply_changes=False):
    state = json.load(open(STATE_PATH, encoding='utf-8'))
    profs = dispatcher.load_professors()
    tier_s = [p for p in profs if p.get('tier') == 'S']

    stats = collections.Counter()
    rejected_records = []
    overflow_fixes = 0

    for p in tier_s:
        pid = str(p['id'])
        e = state.setdefault(pid, {})
        title = e.get('paperTitle', '')
        conn = e.get('proposedConnection', '')
        fr = is_fr(p)

        # ---- no paper selected: label as unverified relevance -------------
        if not title:
            if 'paperRelevanceStatus' not in e:
                e['paperRelevanceStatus'] = 'unverified'
                e['paperRelevanceReason'] = 'no paper could be verified in the first pass'
            stats['unverified'] += 1
            continue

        tl = title.lower()
        ptoks = content_tokens(p.get('alignment', '') + ' ' + p.get('lab', ''))
        ttoks = content_tokens(title)

        prof_overlap = len(ttoks & ptoks)
        omar_hit = None
        for kws, en, fr_a in OMAR_AREAS:
            if any(kw in tl for kw in kws):
                omar_hit = (kws, en, fr_a)
                break

        # ---- relevance decision -------------------------------------------
        strong = omar_hit is not None and prof_overlap >= 1
        weak_but_omar = omar_hit is not None and prof_overlap == 0

        is_preserved = (
            p['name'] in PRESERVE_CONN
            or bool(e.get('connectionReason'))
            or e.get('reviewStatus') == 'human_reviewed'
            or e.get('connectionConfidence') == 'verified'
        )

        if is_preserved:
            # keep bespoke / manually curated connection; still record relevance verdict
            if strong or weak_but_omar:
                e['paperRelevanceStatus'] = 'accepted'
                e['paperRelevanceReason'] = 'verified official-source bespoke connection'
                e['paperTopicVerified'] = True
                e.setdefault('connectionConfidence', 'paper_verified')
                stats['preserved_bespoke_accepted'] += 1
            else:
                e.setdefault('paperRelevanceStatus', 'accepted')
                e.setdefault('paperRelevanceReason', 'bespoke connection based on verified official source')
                stats['preserved_bespoke_accepted'] += 1
            continue

        if not e.get('paperAuthorsVerified', False):
            e['paperRelevanceStatus'] = 'unverified'
            e['paperRelevanceReason'] = 'authorship could not be fully verified'
            e['connectionConfidence'] = 'inferred'
            e['proposedConnection'] = dispatcher.build_smart_connection(p, is_french=fr)
            stats['downgraded_unverified'] += 1
            continue

        if strong:
            area_en, area_fr = (omar_hit[1], omar_hit[2]) if omar_hit else ('machine learning research', 'recherche en apprentissage automatique')
            track = match_track_tail(tl)
            topic = topic_phrase(title)
            if fr:
                new_conn = f'Je me suis intéressé à vos travaux récents sur « {topic} » ({e.get("paperYear", "")}).'
                tail_b = " Avec Flower, j'ai développé un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg dans cette expérience)."
                tail_a = " Pendant mon stage, j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles de diffusion discrète pour le langage (DiffusionBERT et LLaDA)."
            else:
                new_conn = f'I was interested in your recent work on {topic} ({e.get("paperYear", "")}).'
                tail_b = ' I built a four-client Flower chest X-ray system with non-IID clients and tested an inverse-validation-loss aggregation rule, improving Macro-F1 by 0.6 points over FedAvg in that experiment.'
                tail_a = ' During my internship, I implemented image generative models (DDPMs, VAEs, and RealNVP) and discrete-diffusion language models (DiffusionBERT and LLaDA).'
            tail = tail_b if track == 'B' else tail_a
            if len((new_conn + tail).split()) <= 55 + 10:
                new_conn += tail
            if new_conn != conn:
                stats['connections_rephrased'] += 1
            e['proposedConnection'] = new_conn
            e['paperRelevanceStatus'] = 'accepted'
            e['paperRelevanceReason'] = f'topic matches documented research focus ({prof_overlap} shared terms)'
            e['paperTopicVerified'] = True
            e['connectionConfidence'] = 'paper_verified'
            stats['accepted'] += 1
        elif weak_but_omar:
            # touches Omar's area but far from the professor's main focus
            e['paperRelevanceStatus'] = 'rejected'
            e['paperRelevanceReason'] = f"paper topic '{title[:50]}' only weakly related to professor's main research"
            e['connectionConfidence'] = 'inferred'
            e['proposedConnection'] = dispatcher.build_smart_connection(p, is_french=fr)
            rejected_records.append((p['name'], title[:60]))
            stats['rejected_weak_topic'] += 1
        else:
            e['paperRelevanceStatus'] = 'rejected'
            e['paperRelevanceReason'] = "paper unrelated to both professor's main research and Omar's areas"
            e['connectionConfidence'] = 'inferred'
            e['proposedConnection'] = dispatcher.build_smart_connection(p, is_french=fr)
            rejected_records.append((p['name'], title[:60]))
            stats['rejected_unrelated'] += 1

    # ---- overflow guard: full email must stay <= 145 words --------------------
    trimmed = 0
    for p in tier_s:
        pid = str(p['id'])
        e = state.get(pid, {})
        conn = e.get('proposedConnection', '')
        pe = dispatcher.enrich_professor(p, state)
        worst = max(len(dispatcher.format_email_content(pe, variant_idx=v)[1].split())
                    for v in range(3))
        while worst > 145 and '. ' in conn:
            conn = conn.rsplit('. ', 1)[0] + '.'
            e['proposedConnection'] = conn
            pe = dispatcher.enrich_professor(p, state)
            worst = max(len(dispatcher.format_email_content(pe, variant_idx=v)[1].split())
                        for v in range(3))
            trimmed += 1
        if worst > 145:
            overflow_fixes += 1
            print('STILL OVER:', p['name'], worst)

    if apply_changes:
        with open(STATE_PATH, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        print('💾 [APPLY] Saved updated state to labcompass_state.json')
    else:
        print('🔍 [DRY RUN] No disk changes made. Pass --apply to write to labcompass_state.json')

    # ---- final QA scan ---------------------------------------------------------
    issues = collections.Counter()
    words = []
    samples = {}
    conns = collections.Counter()
    for p in tier_s:
        pid = str(p['id'])
        e = state.get(pid, {})
        conns[e.get('proposedConnection', '')] += 1
        conn = e.get('proposedConnection', '')
        if re.search(r'\b(meeting|zoom|call )\b|VRP', conn, re.I):
            issues['banned_conn'] += 1
        if re.search(r'scholarship|bourse', conn, re.I):
            issues['scholarship_conn'] += 1
        if ('90.4' in conn or '90,4' in conn) and re.search(r'federated|fédéré|non-IID', conn, re.I):
            issues['metric_90.4_federated'] += 1; samples.setdefault('metric', p['name'])
        if 'caught my attention' in conn or 'ont retenu mon attention' in conn:
            if e.get('connectionConfidence') != 'fallback':
                issues['generic_in_accepted'] += 1; samples.setdefault('generic', p['name'])
        honorific = re.compile(r'^(?:highly[ -]cited|frontier|world[- ]?renowned|award[- ]winning|distinguished|leading|renowned)?\s*(?:\w+\s+){0,2}?(?:leader|expert|pioneer|authority|figure|founder|researcher|chair|fellow)s?\s*(?:in|of|at)\b', re.I)
        m = re.search(r'(?:work on|travaux .*?sur|recent work on) (.+?) \(?\d{0,4}\)? ?(?:connects|rejoignent)', conn)
        if m and honorific.match(m.group(1).strip()):
            issues['honorific_leak'] += 1; samples.setdefault('hon', p['name'] + ': ' + m.group(1)[:40])
        pe = dispatcher.enrich_professor(p, state)
        fr = is_fr(p)
        for v in range(3):
            body = dispatcher.format_email_content(pe, variant_idx=v)[1]
            wc = len(body.split()); words.append(wc)
            if wc > 145: issues['over_145'] += 1; samples.setdefault('o145', f"{p['name']} v{v}")
            if fr and not re.search(r'[éèêàçûô]|Vos |Votre |Je |CV joint', body):
                issues['fr_english_body'] += 1; samples.setdefault('langfr', p['name'])
            if not fr and re.search(r'Madame, Monsieur|Bien cordialement|Vos travaux', body):
                issues['en_french_body'] += 1; samples.setdefault('langen', p['name'])
            if re.search(r'\b(meeting|Zoom)\b|VRP', body, re.I): issues['meeting_vrp_email'] += 1
            if re.search(r'scholarship|bourse', body, re.I): issues['scholarship_email'] += 1

    dup_conns = {k[:50]: v for k, v in conns.items() if v > 1}
    print('=== SECOND-PASS RESULTS ===')
    print('stats:', dict(stats))
    print('rejected list:', len(rejected_records))
    for n, t in rejected_records[:12]:
        print('   REJECTED:', n, '|', t)
    print('overflow trims applied:', trimmed, '| still over:', overflow_fixes)
    print('word-count range:', min(words), '-', max(words))
    print('duplicate connections:', len(dup_conns), dict(list(dup_conns.items())[:5]))
    print('issues:', dict(issues) or 'NONE')
    for k, s in samples.items(): print('sample', k, ':', s)

def main():
    parser = argparse.ArgumentParser(description="Second-pass quality correction over Tier-S records.")
    parser.add_argument("--apply", action="store_true", help="Apply and persist changes to labcompass_state.json (default is dry run)")
    args = parser.parse_args()
    run_qc(apply_changes=args.apply)

if __name__ == "__main__":
    main()
