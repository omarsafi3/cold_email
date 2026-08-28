#!/usr/bin/env python3
"""
LabCompass High-Conversion Automated Cold Outreach Engine
=========================================================
Author: Omar Safi Research Pipeline
Connects to LabCompass database (data.js) and sends research-heavy, bespoke,
bilingual cold application emails with CV and TOEFL score report attachments via Gmail SMTP.

Key Features:
1. Smart Research Connection Engine (links PI alignment to Omar's concrete achievements)
2. 3 Anti-Spam Structural Variants per track to protect deliverability
3. Automated Polite Follow-up Engine (--follow-up for 10-14 day interval)
4. Timezone Intelligence & Optimal Send Window Alerts (29 countries)
5. Interactive Tier S Mode (--interactive for preview-and-edit)
6. Live Campaign Analytics Dashboard (--stats)
7. Dual PDF Attachments (Omar_Safi_CV_Complete.pdf + TOEFL_Score_Report_3310765.pdf)
"""

import os
import sys
import json
import time
import random
import argparse
import smtplib
import re
import hashlib
import math
from collections import defaultdict, deque, Counter
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import datetime, timezone, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_JS_PATH = os.path.join(BASE_DIR, "data.js")
STATE_JSON_PATH = os.path.join(BASE_DIR, "labcompass_state.json")
SENT_LOG_PATH = os.path.join(BASE_DIR, "sent_history.json")
ENV_PATH = os.path.join(BASE_DIR, ".env")
SUPPRESSION_PATH = os.path.join(BASE_DIR, "suppression_list.txt")

CV_DEFAULT_PATH = "/home/omar/Desktop/Omar_Safi_CV_Complete.pdf"
TOEFL_DEFAULT_PATH = "/home/omar/Downloads/TOEFL_Score_Report_3310765.pdf"

SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587

# Fallback zones are intentionally coarse; data.js entries can override them with
# an IANA timezone in the optional `timezone` field.
COUNTRY_TIMEZONES = {
    "Canada": "America/Toronto", "United States": "America/New_York",
    "United Kingdom": "Europe/London", "Ireland": "Europe/Dublin",
    "France": "Europe/Paris", "Germany": "Europe/Berlin", "Switzerland": "Europe/Zurich",
    "Netherlands": "Europe/Amsterdam", "Belgium": "Europe/Brussels", "Sweden": "Europe/Stockholm",
    "Denmark": "Europe/Copenhagen", "Norway": "Europe/Oslo", "Finland": "Europe/Helsinki",
    "Austria": "Europe/Vienna", "Italy": "Europe/Rome", "Spain": "Europe/Madrid",
    "Portugal": "Europe/Lisbon", "Greece": "Europe/Athens", "Czech Republic": "Europe/Prague",
    "Poland": "Europe/Warsaw", "Luxembourg": "Europe/Luxembourg",
    "Saudi Arabia": "Asia/Riyadh", "United Arab Emirates": "Asia/Dubai", "Singapore": "Asia/Singapore",
    "Hong Kong": "Asia/Hong_Kong", "Japan": "Asia/Tokyo", "South Korea": "Asia/Seoul",
    "Australia": "Australia/Sydney", "New Zealand": "Pacific/Auckland",
}

# Country fallbacks are useful but too coarse for large countries. These hints
# improve scheduling when a record has no explicit IANA timezone.
UNIVERSITY_TIMEZONE_HINTS = {
    "british columbia": "America/Vancouver", "simon fraser": "America/Vancouver",
    "calgary": "America/Edmonton", "alberta": "America/Edmonton",
    "saskatchewan": "America/Regina", "manitoba": "America/Winnipeg",
    "toronto": "America/Toronto", "mcgill": "America/Toronto",
    "concordia": "America/Toronto", "dalhousie": "America/Halifax",
    "ottawa": "America/Toronto", "carleton": "America/Toronto",
    "waterloo": "America/Toronto", "queen's": "America/Toronto", "queens university": "America/Toronto",
    "montréal": "America/Toronto", "montreal": "America/Toronto",
    "new south wales": "Australia/Sydney", "sydney": "Australia/Sydney",
    "melbourne": "Australia/Melbourne", "victoria": "Australia/Melbourne",
    "queensland": "Australia/Brisbane", "brisbane": "Australia/Brisbane",
    "western australia": "Australia/Perth", "perth": "Australia/Perth",
}

# Kept as a compatibility fallback for callers that imported this constant.
COUNTRY_UTC_OFFSETS = {
    "Canada": -4, # Eastern/Atlantic average (EDT/EST)
    "United States": -4,
    "United Kingdom": 1, # BST/GMT
    "Ireland": 1,
    "France": 2, # CEST
    "Germany": 2,
    "Switzerland": 2,
    "Netherlands": 2,
    "Belgium": 2,
    "Sweden": 2,
    "Denmark": 2,
    "Norway": 2,
    "Finland": 3,
    "Austria": 2,
    "Italy": 2,
    "Spain": 2,
    "Portugal": 1,
    "Greece": 3,
    "Czech Republic": 2,
    "Poland": 2,
    "Luxembourg": 2,
    "Saudi Arabia": 3,
    "United Arab Emirates": 4,
    "Singapore": 8,
    "Hong Kong": 8,
    "Japan": 9,
    "South Korea": 9,
    "Australia": 10, # AEST average
    "New Zealand": 12,
}

FOLLOWUP_MIN_DAYS = 10
FOLLOWUP_MAX_DAYS = 14
MAX_AUTOMATED_FOLLOWUPS = 1
MAX_FOLLOWUPS_PER_DAY = 8

def load_env_file():
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if k and not os.getenv(k):
                        os.environ[k] = v

load_env_file()

def load_professors():
    if not os.path.exists(DATA_JS_PATH):
        raise FileNotFoundError(f"data.js not found at {DATA_JS_PATH}")
    with open(DATA_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    start = content.find("[")
    end = content.rfind("]")
    return json.loads(content[start:end+1])

def load_state():
    if os.path.exists(STATE_JSON_PATH):
        try:
            with open(STATE_JSON_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_state(state):
    with open(STATE_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

def load_sent_history():
    if os.path.exists(SENT_LOG_PATH):
        try:
            with open(SENT_LOG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def load_suppression_list():
    """Load addresses that must never be contacted by the dispatcher."""
    if not os.path.exists(SUPPRESSION_PATH):
        return set()
    with open(SUPPRESSION_PATH, "r", encoding="utf-8") as f:
        return {
            line.strip().lower()
            for line in f
            if line.strip() and not line.lstrip().startswith("#")
        }

SURNAME_PARTICLES = {
    "van", "von", "de", "del", "della", "den", "der", "di", "da", "dos",
    "du", "la", "le", "el", "bin", "al", "ter", "ten",
}

def polite_surname(name):
    """Return the greeting surname, keeping particles ('Anton van den Hengel' -> 'van den Hengel')."""
    parts = (name or "").split()
    if not parts:
        return "Professor"
    idx = len(parts) - 1
    while idx > 0 and parts[idx - 1].lower() in SURNAME_PARTICLES:
        idx -= 1
    return " ".join(parts[idx:])

def enrich_professor(prof, state):
    """Merge CRM-only research metadata into a directory record for dispatch."""
    enriched = dict(prof)
    crm = state.get(str(prof.get("id")), {})
    mapping = {
        "recentPaperUrl": "recent_paper_url",
        "evidenceUrl": "evidence_url",
        "proposedConnection": "proposed_connection",
        "timezone": "timezone",
        "connectionConfidence": "connection_confidence",
        "paperRelevanceStatus": "paper_relevance_status",
        "paperTitle": "paper_title",
        "paperYear": "paper_year",
        "connectionReason": "connection_reason",
        "reviewStatus": "review_status",
    }
    for source, target in mapping.items():
        if crm.get(source):
            enriched[target] = crm[source]
    return enriched

def automatic_candidate_rank(prof):
    """Rank eligible contacts deterministically for no-ID automation."""
    try:
        priority = int(prof.get("priority", 0))
    except (TypeError, ValueError):
        priority = 0
    confidence_score = {
        "verified": 3,
        "paper_verified": 2,
        "inferred": 1,
        "fallback": 0,
    }.get(prof.get("connection_confidence"), 0)
    relevance_score = {
        "accepted": 2,
        "preserved": 2,
        "unverified": 1,
        "rejected": 0,
    }.get(prof.get("paper_relevance_status"), 0)
    try:
        stable_id = int(prof.get("id", 0))
    except (TypeError, ValueError):
        stable_id = 0
    return (-priority, -confidence_score, -relevance_score, stable_id)

GENERIC_CONN_RE = re.compile(
    r"caught my attention|caught my interest|ont retenu mon attention|my background spans", re.I)

def get_dispatch_block_reason(prof, daily_limit=50, body=None):
    """Return a human-readable reason a local/browser send must be blocked."""
    email = (prof.get("email") or "").strip().lower()
    if not email or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return "Recipient email is missing or malformed"
    if email in load_suppression_list():
        return "Recipient is on suppression_list.txt"

    state = load_state()
    current = state.get(str(prof.get("id")), {}) if prof.get("id") is not None else {}
    if current.get("status", "not_contacted") != "not_contacted":
        return f"CRM status is already '{current.get('status')}'"

    if current.get("dispatchEligible") is False:
        return current.get("dispatchBlockReason") or "Dispatch disabled for this record"

    history = load_sent_history()
    if any((entry.get("email") or "").strip().lower() == email for entry in history):
        return "Recipient already appears in sent_history.json"

    if prof.get("tier") == "S" and not (
        prof.get("evidence_url") or prof.get("portfolio_url") or prof.get("github")
        or prof.get("proposed_connection") or prof.get("custom_hook") or current.get("evidenceUrl")
        or current.get("proposedConnection")
    ):
        return "Tier S requires a reviewed connection or evidence URL before sending"

    if prof.get("tier") in {"S", "Tier 1", "1", 1} and not has_specific_routing(prof) and not (
        prof.get("proposed_connection") or prof.get("custom_hook") or current.get("proposedConnection")
    ):
        return "High-priority contact needs a specific research connection before sending"

    # Connection-quality gate: generic fallback wording must never dispatch
    # automatically. The only exception is an explicit dispatchEligible=true
    # marker on the record paired with a non-generic connection.
    conn = (body or "") or (current.get("proposedConnection") or "")
    if GENERIC_CONN_RE.search(conn) and current.get("dispatchEligible") is not True:
        return "No defensible research connection"

    today = datetime.now().date().isoformat()
    sent_today = sum(
        1 for entry in history
        if (entry.get("timestamp") or "")[:10] == today and not entry.get("followup_sent", False)
    )
    if sent_today >= daily_limit:
        return f"Daily initial-send limit reached ({daily_limit})"
    return None

def variant_index(prof, campaign="initial"):
    """Assign a stable variant per professor so previews, sends, and logs agree."""
    key = f"{campaign}:{prof.get('id') or prof.get('email') or prof.get('name', '')}"
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 3

def record_sent_email(prof, sender_email, is_followup=False):
    history = load_sent_history()
    now_iso = datetime.now().isoformat()
    
    if is_followup:
        for entry in history:
            if str(entry.get("id")) == str(prof["id"]) or entry.get("email", "").lower() == prof["email"].lower():
                entry["followup_timestamp"] = now_iso
                entry["followup_sent"] = True
                break
    else:
        entry = {
            "id": prof["id"],
            "name": prof["name"],
            "email": prof["email"],
            "university": prof["university"],
            "country": prof["country"],
            "track": prof["track"],
            "tier": prof["tier"],
            "timestamp": now_iso,
            "sender": sender_email,
            "followup_sent": False
        }
        if prof.get("variant") is not None:
            entry["variant"] = prof["variant"]
        history.append(entry)

    with open(SENT_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)
        
    state = load_state()
    id_str = str(prof["id"])
    if id_str not in state:
        state[id_str] = {}
    if is_followup:
        state[id_str]["followup_sent"] = True
        state[id_str]["lastFollowup"] = now_iso
    else:
        state[id_str]["status"] = "sent"
        state[id_str]["lastContact"] = now_iso
        state[id_str]["lastMessageType"] = "initial"
    save_state(state)

def clean_raw_alignment(raw):
    if not raw:
        return "generative diffusion models and deep representation learning"
    clean = raw.strip().rstrip(".")
    # Remove leading prefixes and noise
    prefixes = [
        "Canada CIFAR AI Chair and former Google Brain Magenta visiting scientist",
        "Canada CIFAR AI Chair", "Vector Faculty", "Mila Faculty", "Amii Fellow",
        "ERC Grantee", "ELLIS Fellow", "Director of", "Major figure in",
        "Leading expert in", "Pioneer in", "Pioneer at the intersection of", "Pioneer at",
        "Specializing in", "Research focused on", "Known for", "Specialist in", "Expert in",
        "International pioneer in", "World authority in", "Leading figure in", "Top researcher in",
        "Leading researcher in", "Renowned researcher in",
        "Pioneering founder of", "Foundational researcher in",
        "Pioneer of", "Creator of",
        "Pioneers", "Researches", "Focuses on", "Focuses", "Studies", "Develops",
        "World-renowned", "Researcher in", "Research scientist in",
        "Wavelet pioneer and foundational researcher in", "Frontier researcher in",
        "Highly cited leader in",
        "former Google Brain Magenta visiting scientist specializing in"
    ]
    for prefix in prefixes:
        if clean.lower().startswith(prefix.lower()):
            clean = clean[len(prefix):].lstrip(" ;:,")

    # Database descriptions sometimes use a grammatical lead-in that is fine
    # in the source record but embarrassing after "Your work on ...". Strip
    # those forms generically, including inflections not covered above.
    lead_in_patterns = [
        r"^(?:world[- ]leading|world[- ]renowned|world leader in|international leader in|internationally recognized for|internationally renowned for|international pioneer in|leading (?:expert|researcher|research|authority|statistician|pioneer) in|leading in|pioneering(?: research)?(?: at the intersection of)?|pioneered|speciali[sz](?:es|ed|ing) in|research(?:es| focused on)|focus(?:es|ed) on|expertise in|renowned (?:leader|authority) in|renowned for|top researcher in|major figure in|foundational (?:researcher|pioneer) in|foundational)\s+",
        r"^(?:(?:highly[ -]cited|global|world|key|national|eminent|renowned|leading|noted|veteran|frontier)\s+)*(?:[A-Za-z][\w-]*\s+){0,2}?(?:leader|expert|pioneer|authority|figure|founder|co-founder|researcher|scientist|chair|fellow|visionary)s?\s+(?:in|of|at)\s+",
        r"^(?:highly[ -]cited\s+)?(?:leader|expert|pioneer|authority|figure|researcher|chair)\s+(?:in|of|at)\s+",
        r"^(?:world leader|internationally recognized|internationally renowned|leading researcher|researcher|research scientist|leading|pioneering|specializes|specialised|focuses|researches|investigates|develops|studies|explores|leads|applies|expertise|renowned leader|renowned)\s+",
    ]
    changed = True
    while changed:
        changed = False
        for pattern in lead_in_patterns:
            updated = re.sub(pattern, "", clean, count=1, flags=re.IGNORECASE).lstrip(" ;:,")
            if updated != clean:
                clean = updated
                changed = True
            
    if ";" in clean:
        parts = [p.strip() for p in clean.split(";") if p.strip()]
        clean = parts[-1]

    # A semicolon may reveal a second lead-in ("Director ...; pioneer in ...").
    for pattern in lead_in_patterns:
        clean = re.sub(pattern, "", clean, count=1, flags=re.IGNORECASE).lstrip(" ;:,")
    clean = re.sub(r"^(?:pioneer|authority|leader)\s+(?:in|of)\s+", "", clean, count=1, flags=re.IGNORECASE)
    clean = re.sub(
        r"^(?:global|world|international)\s+(?:authority|leader|expert|specialist|scholar)\s+(?:in|of|on)\s+",
        "", clean, count=1, flags=re.IGNORECASE
    )
    clean = re.sub(
        r"^(?:(?:senior|junior)\s+)?(?:specialist|scholar|expert|authority|leader)\s+(?:in|of|on)\s+",
        "", clean, count=1, flags=re.IGNORECASE
    )
    # Career-history lead-ins describe the person, not the research topic.
    # Keep only the actual work after verbs such as "developing".
    clean = re.sub(
        r"^(?:former|current)\s+.+?\b(?:researcher|scientist|faculty|professor)\s+(?:developing|working on|studying|researching)\s+",
        "", clean, count=1, flags=re.IGNORECASE
    )
    clean = re.sub(r"^(?:senior\s+)?scholar\s+in\s+", "", clean, count=1, flags=re.IGNORECASE)
    
    clean = re.sub(r"^(and\s+|at\s+the\s+intersection\s+of\s+)", "", clean, flags=re.IGNORECASE)
    return clean.strip().rstrip(".")

def concise_alignment(raw, max_words=9):
    """Keep the PI-specific phrase clean, readable, and grammatical without trailing dots."""
    clean = clean_raw_alignment(raw)
    clean = re.sub(r"\s+", " ", clean).strip()
    
    # Split by comma or 'and' to get distinct sub-topics
    clauses = [re.sub(r"^and\s+", "", c.strip(), flags=re.IGNORECASE) for c in clean.split(",") if c.strip()]
    
    # Select whole clauses within budget; count the joining word so the
    # assembled phrase never exceeds the cap and gets amputated mid-clause.
    selected = []
    total_w = 0
    for cl in clauses:
        w_len = len(cl.split())
        joiner = 1 if selected else 0
        if total_w + w_len + joiner <= max_words or not selected:
            selected.append(cl)
            total_w += w_len + joiner
        else:
            break

    if len(selected) > 1:
        res = ", ".join(selected[:-1]) + " and " + selected[-1]
    elif selected:
        res = selected[0]
    else:
        res = clean

    # Safety cut only for the rare single over-long clause (no comma boundaries).
    if len(selected) == 1 and total_w > max_words:
        words = res.split()
        res = " ".join(words[:max_words]).rstrip(",;:")

    res = res.rstrip(".,;:")
    if res.count("(") > res.count(")"):
        res = res.rsplit("(", 1)[0].rstrip(" ,;:")
    # A topic phrase may never end on a dangling connector ("... deep learning in" or "... from").
    while re.search(
        r"\s+(?:and|or|in|on|of|to|for|from|with|at|by|via|using|the|a|an|toward|towards|into|through|as|de|la|le|les|dans|au|aux|et|ou|à|par|pour|sur)$",
        res, flags=re.IGNORECASE
    ):
        res = re.sub(
            r"\s+(?:and|or|in|on|of|to|for|from|with|at|by|via|using|the|a|an|toward|towards|into|through|as|de|la|le|les|dans|au|aux|et|ou|à|par|pour|sur)$",
            "", res, flags=re.IGNORECASE
        )
    return res

def has_language_signal(text):
    """Match language terms without false positives such as 'text' in 'texture'."""
    return bool(re.search(
        r"\b(?:language models?|llms?|nlp|non-autoregressive|sequences?|texts?|speech|discrete|translation|summarization|information retrieval)\b",
        text,
        flags=re.IGNORECASE,
    ))

def calibrate_connection_tone(connection):
    """Soften generated overlap claims without adding generic praise."""
    # Apply these case-insensitively because CRM-enriched bespoke drafts and
    # automatically generated text do not always use the same capitalization.
    replacements = [
        (r"(Your work on|Your recent work on)\s+(?:global|world|international)\s+(?:authority|leader|expert|specialist|scholar)\s+(?:in|of|on)\s+", r"\1 "),
        (r"(Your work on|Your recent work on)\s+(?:specialist|scholar|expert|authority|leader)\s+(?:in|of|on)\s+", r"\1 "),
        (r"(Vos travaux (?:en|sur)|Vos recherches (?:en|sur))\s+(?:global|mondial|international)\s+(?:expert|spécialiste|autorité|leader|chercheur)\s+(?:en|dans|sur)\s+", r"\1 "),
        (r"connects directly to my experience in", "is relevant to my experience in"),
        (r"connects directly to my research in", "is relevant to my research in"),
        (r"connects directly to my work on", "relates to my work on"),
        (r"connects directly to my work", "relates to my work"),
        (r"connects directly with my ", "is relevant to my "),
        (r"connects directly to my ", "is relevant to my "),
        (r"connects with my experience in", "is relevant to my experience in"),
        (r"connects with my ", "is relevant to my "),
        (r"connects to my experience in", "relates to my experience in"),
        (r"connects to my research in", "relates to my research in"),
        (r"connects to my ", "relates to my "),
        ("It complements my federated chest X-ray classifier", "I have also worked on a federated chest X-ray classifier"),
        ("This echoes my blockwise-decoding research", "I have also explored blockwise decoding"),
        ("targets exactly my intersection:", "is closely related to an area I have explored:"),
        ("so does my work:", "This is relevant to my work:"),
        ("is exactly what I want to work on", "is an area I would be interested in exploring"),
        ("is what I want to study at scale", "is an area I would be interested in studying further"),
        ("could be a promising PFE direction", "could be a possible PFE direction"),
        ("rejoignent directement mon expérience", "sont en lien avec mon expérience"),
        ("rejoignent directement mes recherches", "sont en lien avec mes recherches"),
        ("rejoignent mon expérience", "sont en lien avec mon expérience"),
        ("rejoignent mes recherches", "sont en lien avec mes recherches"),
        ("Cela complète mon classificateur fédéré", "J'ai également travaillé sur un classificateur fédéré"),
        ("Cela fait écho à mon décodage par blocs", "J'ai également exploré le décodage par blocs"),
        (
            r"is relevant to my research in generative AI, particularly discrete diffusion, efficient non-autoregressive generation, and language modeling\.",
            "relates to my internship, where I implemented image generative models (DDPMs, VAEs, and RealNVP) and compact discrete-diffusion language models (DiffusionBERT and LLaDA), with energy-guided and blockwise decoding.",
        ),
        (
            r"is relevant to my experience in generative modeling, spanning continuous and discrete diffusion models as well as normalizing flows\.",
            "relates to my internship, where I implemented image generative models (DDPMs, VAEs, and RealNVP) and compact discrete-diffusion language models from recent work (DiffusionBERT and LLaDA).",
        ),
        (
            r"is relevant to my experience in federated and distributed learning, particularly non-IID training and aggregation strategies\.",
            "is relevant to my federated work: I built a four-client Flower chest X-ray system with non-IID clients and tested inverse-validation-loss aggregation, improving Macro-F1 by 0.6 points over FedAvg in that setting.",
        ),
        (
            r"is relevant to my experience in federated learning and medical AI, including distributed computer vision for healthcare data\.",
            "is relevant to my federated medical-AI work: I built a four-client Flower chest X-ray system with non-IID clients and tested inverse-validation-loss aggregation, improving Macro-F1 by 0.6 points over FedAvg in that setting.",
        ),
        (
            r"sont en lien avec mes recherches en IA générative, notamment la diffusion discrète, la génération non autorégressive efficace et les modèles de langue\.",
            "sont en lien avec mon stage, où j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles compacts de diffusion discrète pour le langage (DiffusionBERT et LLaDA), avec guidage par énergie et décodage par blocs.",
        ),
        (
            r"sont en lien avec mon expérience en modélisation générative, qui couvre les modèles de diffusion continus et discrets ainsi que les flux normalisants\.",
            "sont en lien avec mon stage, où j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles compacts de diffusion discrète pour le langage (DiffusionBERT et LLaDA).",
        ),
        (
            r"sont en lien avec mon expérience en apprentissage fédéré et distribué, notamment l'entraînement non-IID et les stratégies d'agrégation\.",
            "sont en lien avec mon travail fédéré : j'ai développé avec Flower un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg).",
        ),
        (
            r"sont en lien avec mon expérience en apprentissage fédéré et en IA médicale, notamment la vision par ordinateur appliquée aux données de santé\.",
            "sont en lien avec mon travail fédéré : j'ai développé avec Flower un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg).",
        ),
    ]
    for old, new in replacements:
        connection = re.sub(old, new, connection, flags=re.IGNORECASE)
    return connection

def is_templated_paper_connection(connection):
    """Return whether a connection came from the bulk paper template."""
    return bool(re.match(
        r"^(?:Your recent work on|Vos travaux récents sur|I was interested in your recent work on|Je me suis intéressé à vos travaux récents sur)",
        (connection or "").strip(),
        flags=re.IGNORECASE,
    ))

def paper_connection_is_defensible(prof, connection):
    """Require an explicit topical signal before citing a paper in an email.

    Authorship verification alone is insufficient: a professor may co-author a
    clinical or administrative paper that has no useful relationship to Omar's
    work. Ambiguous cases fall back to the professor's documented research area.
    """
    title = (prof.get("paper_title") or "").lower()
    connection_lower = (connection or "").lower()
    if not title:
        return False

    # Keep the subject line, routing narrative, and paper paragraph aligned.
    # A paper-enrichment pass can find a valid language/generative paper for a
    # primarily medical/federated record (or vice versa); sending that mixed
    # narrative makes the message look mechanically assembled. In that case,
    # use the normal alignment-based paragraph instead.
    route = resolve_lead_track(prof)
    if route.startswith("B-") and re.search(
        r"blockwise decoding|discrete-diffusion|generative modeling|génération de langage|modélisation générative|décodage par blocs",
        connection_lower,
        flags=re.IGNORECASE,
    ):
        return False
    if route.startswith("A-") and re.search(
        r"federated chest X-ray|classificateur fédéré|federated and distributed learning|apprentissage fédéré et distribué|medical AI|IA médicale",
        connection_lower,
        flags=re.IGNORECASE,
    ):
        return False

    if re.search(r"federated chest x-ray|classificateur fédéré", connection_lower):
        signals = (
            "federat", "distributed", "decentrali", "non-iid", "client",
            "privacy", "private learning", "edge learning", "aggregation",
            "medical imag", "image", "imaging", "mri", "x-ray", "radiolog",
            "ultrasound", "segmentation", "computer vision", "patholog",
            "histolog", "microscop", "retina", "fundus", "tomograph",
            "reconstruction",
        )
    elif re.search(r"blockwise decoding|décodage par blocs", connection_lower):
        signals = (
            "diffusion", "generative", "generation", "synthesis", "flow matching",
            "normalizing flow", "denois", "score-based", "inverse problem",
            "posterior sampling", "variational autoencoder", "latent variable",
            "language model", "llm", "nlp", "text", "speech", "translation",
            "summari", "autoregressive", "non-autoregressive", "token", "prompt",
            "transformer", "sequence generation", "dialog", "question answering",
            "retrieval",
        )
    elif any(term in connection_lower for term in ("medical image analysis", "imagerie médicale")):
        signals = (
            "medical imag", "image", "imaging", "mri", "x-ray", "radiolog",
            "ultrasound", "sonograph", "segmentation", "computer vision",
            "patholog", "histolog", "microscop", "retina", "fundus",
            "tomograph", "reconstruction",
        )
    elif any(term in connection_lower for term in (
        "federated and distributed learning", "apprentissage fédéré et distribué"
    )):
        signals = (
            "federat", "distributed", "decentrali", "non-iid", "client",
            "privacy", "private learning", "edge learning", "aggregation",
        )
    elif any(term in connection_lower for term in (
        "generative and diffusion modeling", "generative modeling",
        "modélisation générative et par diffusion",
    )):
        signals = (
            "diffusion", "generative", "generation", "synthesis", "flow matching",
            "normalizing flow", "denois", "score-based", "inverse problem",
            "posterior sampling", "variational autoencoder", "latent variable",
        )
    elif any(term in connection_lower for term in (
        "efficient language-model generation", "génération de langage efficace"
    )):
        signals = (
            "language model", "llm", "nlp", "text", "speech", "translation",
            "summari", "autoregressive", "non-autoregressive", "token", "prompt",
            "transformer", "sequence generation", "dialog", "question answering",
            "retrieval",
        )
    else:
        return False
    return any(signal in title for signal in signals)

def soften_templated_paper_connection(connection):
    """Express paper interest without asserting that two projects directly overlap."""
    connection = calibrate_connection_tone(connection)
    connection = re.sub(
        r"^Your recent work on (.+?\(\d{4}\)) is relevant to my experience in [^.]+\.\s*",
        r"I was interested in your recent work on \1. ",
        connection,
        count=1,
        flags=re.IGNORECASE,
    )
    connection = re.sub(
        r"^Vos travaux récents sur (.+?\(\d{4}\)) sont en lien avec mon expérience en [^.]+\.\s*",
        r"Je me suis intéressé à vos travaux récents sur \1. ",
        connection,
        count=1,
        flags=re.IGNORECASE,
    )
    # Keep paper-grounded French hooks concise enough for the complete email.
    connection = re.sub(
        r"^(Je me suis intéressé à vos travaux récents sur .+?\(\d{4}\)\.)\s+Pendant mon stage, j'ai implémenté des modèles génératifs pour les images \(DDPM, VAE, RealNVP\) et des modèles compacts de diffusion discrète pour le langage \(DiffusionBERT et LLaDA\), avec guidage par énergie et décodage par blocs\."
        , r"\1 Pendant mon stage, j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles de diffusion discrète pour le langage (DiffusionBERT et LLaDA)."
        , connection, count=1, flags=re.IGNORECASE)
    connection = re.sub(
        r"Pendant mon stage, j'ai implémenté des modèles génératifs pour les images \(DDPM, VAE, RealNVP\) et des modèles compacts de diffusion discrète pour le langage \(DiffusionBERT et LLaDA\), avec guidage par énergie et décodage par blocs\.",
        "Pendant mon stage, j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles de diffusion discrète pour le langage (DiffusionBERT et LLaDA).",
        connection, count=1, flags=re.IGNORECASE)
    connection = re.sub(
        r"I have also explored blockwise decoding(?:,| that)?(?: reducing| reduced| that cut)? discrete-diffusion denoising from 512 to 60 steps\.?",
        "During my internship, I implemented image generative models (DDPMs, VAEs, and RealNVP) and discrete-diffusion language models (DiffusionBERT and LLaDA).",
        connection,
        flags=re.IGNORECASE,
    )
    connection = re.sub(
        r"I have also worked on a federated chest X-ray classifier \(90\.0% test accuracy under non-IID splits\)\.",
        "I also built a four-client Flower chest X-ray system with non-IID clients and tested inverse-validation-loss aggregation (+0.6 Macro-F1 over FedAvg in that setting).",
        connection,
        flags=re.IGNORECASE,
    )
    connection = re.sub(
        r"J['’]ai également exploré le décodage par blocs(?:,)? réduisant le débruitage diffusion de 512 à 60 étapes\.",
        "Pendant mon stage, j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles compacts de diffusion discrète pour le langage (DiffusionBERT et LLaDA), avec guidage par énergie et décodage par blocs.",
        connection,
        flags=re.IGNORECASE,
    )
    connection = re.sub(
        r"J['’]ai également travaillé sur un classificateur fédéré de radiographies thoraciques \(90,0% de précision sous non-IID\)\.",
        "J'ai aussi développé avec Flower un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg).",
        connection,
        flags=re.IGNORECASE,
    )
    # Apply the compact French paper tail after the legacy 512-to-60
    # replacement above has run.
    connection = re.sub(
        r"Pendant mon stage, j'ai implémenté des modèles génératifs pour les images \(DDPM, VAE, RealNVP\) et des modèles compacts de diffusion discrète pour le langage \(DiffusionBERT et LLaDA\), avec guidage par énergie et décodage par blocs\.",
        "Pendant mon stage, j'ai implémenté des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles de diffusion discrète pour le langage (DiffusionBERT et LLaDA).",
        connection, count=1, flags=re.IGNORECASE)
    return connection

def build_smart_connection(prof, is_french=False):
    """
    Analyzes professor's alignment keywords and matches to Omar's specific achievements.
    Returns a bespoke, highly credible research-connection paragraph.
    """
    # Manually reviewed connections take precedence over keyword routing.
    reviewed = prof.get("proposed_connection") or prof.get("custom_connection")
    if reviewed:
        if is_templated_paper_connection(reviewed):
            if paper_connection_is_defensible(prof, reviewed):
                return soften_templated_paper_connection(reviewed)
            reviewed = None
        else:
            return calibrate_connection_tone(reviewed)

    raw_align = prof.get("alignment", "")
    custom_hook = (prof.get("custom_hook") or "").strip()
    align_clean = concise_alignment(custom_hook or raw_align)
    text_lower = (raw_align + " " + custom_hook + " " + prof.get("lab", "") + " " + prof.get("department", "")).lower()

    # Prioritize language/NLP/speech and generative modeling over incidental healthcare terms.
    # Signals use inflection-stable stems so plural/gerund forms still match
    # (e.g. "medical imaging" must hit the healthcare branch).
    language_signal = has_language_signal(text_lower)
    generative_signal = any(k in text_lower for k in [
        "generative", "diffusion", "audio", "music", "multimodal",
        "foundation model", "flow matching", "image generation", "video generation", "3d"
    ])
    distributed_signal = any(k in text_lower for k in [
        "federated", "fédéré", "privacy", "distributed", "distribué", "decentralized",
        "non-iid", "robust aggregation"
    ])
    medical_signal = any(k in text_lower for k in [
        "medical imag", "medical imaging", "imagery", "médical", "santé", "oncolog",
        "mri", "x-ray", "x-rays", "radiolog", "clinique", "clinical", "hospital",
        "disease", "pathology", "radiology", "ct scan", "histology", "biomedical", "healthcare ai"
    ])

    # Keep this ordering identical to the subject-track decision. Speech/audio
    # and generative work must not be routed to the medical paragraph merely
    # because a lab also mentions health applications.
    lead_track = resolve_lead_track(prof, text_lower=text_lower,
                                    signals=(language_signal, generative_signal,
                                             distributed_signal, medical_signal))

    if is_french:
        # French connections — résultat chiffré mis en avant dans chaque branche.
        if lead_track == "A-language":
            connection = (
                f"Je me suis intéressé à vos travaux en {align_clean}. Mon stage a porté sur des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles compacts de diffusion discrète pour le langage (DiffusionBERT, LLaDA), avec guidage par énergie et décodage par blocs."
            )
        elif lead_track == "A-generative":
            connection = (
                f"Je me suis intéressé à vos travaux sur {align_clean}. Mon stage a porté sur des modèles génératifs pour les images (DDPM, VAE, RealNVP) et des modèles compacts de diffusion discrète pour le langage (DiffusionBERT, LLaDA)."
            )
        elif lead_track == "B-distributed":
            connection = (
                f"Je me suis intéressé à vos recherches en {align_clean}. Avec Flower, j'ai développé un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg dans cette expérience)."
            )
        elif lead_track == "B-medical":
            connection = (
                f"Je me suis intéressé à vos travaux en {align_clean}. Avec Flower, j'ai développé un système fédéré à quatre clients pour des radiographies thoraciques non-IID et testé une agrégation par perte de validation inverse (+0,6 point de Macro-F1 sur FedAvg dans cette expérience)."
            )
        else:
            connection = (
                f"Vos travaux en {align_clean} ont retenu mon attention. "
                "Mon parcours couvre les modèles de diffusion discrets et continus ainsi que des systèmes fédérés opérationnels, et je pourrais contribuer rapidement à un projet pertinent."
            )
    else:
        # English connections — quantified hook front-loaded in every branch.
        if lead_track == "A-language":
            connection = (
                f"I was particularly interested in your work on {align_clean}. During my internship, I implemented image generative models (DDPMs, VAEs, and RealNVP) and compact discrete-diffusion language models (DiffusionBERT and LLaDA), with energy-guided and blockwise decoding."
            )
        elif lead_track == "A-generative":
            connection = (
                f"I was particularly interested in your work on {align_clean}. During my internship, I implemented image generative models (DDPMs, VAEs, and RealNVP) and compact discrete-diffusion language models (DiffusionBERT and LLaDA)."
            )
        elif lead_track == "B-distributed":
            connection = (
                f"I was particularly interested in your work on {align_clean}. I built a four-client Flower chest X-ray system with non-IID clients and tested an inverse-validation-loss aggregation rule, improving Macro-F1 by 0.6 points over FedAvg in that experiment."
            )
        elif lead_track == "B-medical":
            connection = (
                f"I was particularly interested in your work on {align_clean}. I built a four-client Flower chest X-ray system with non-IID clients and tested an inverse-validation-loss aggregation rule, improving Macro-F1 by 0.6 points over FedAvg in that experiment."
            )
        else:
            connection = (
                f"Your work on {align_clean} caught my attention. "
                "My background spans discrete and continuous diffusion models as well as working federated-learning systems, so I could contribute to a relevant project quickly."
            )

    return connection

def resolve_lead_track(prof, text_lower=None, signals=None):
    """Return the narrative used by both the subject and connection paragraph."""
    raw_track = str(prof.get("track", "A")).upper()
    if text_lower is None:
        text_lower = " ".join(str(prof.get(k, "")) for k in ("alignment", "lab", "department")).lower()
    if raw_track != "AB":
        if raw_track == "B":
            if any(k in text_lower for k in ["federated", "fédéré", "distributed", "distribué", "decentralized", "privacy", "non-iid", "aggregation", "edge ml"]):
                return "B-distributed"
            if any(k in text_lower for k in ["medical", "médical", "clinical", "health", "radiolog", "x-ray", "biomedical", "pathology", "imaging", "mri", "ultrasound", "histolog", "neuroimag", "brain", "cardiac", "cardiovascular", "microscopy", "biosignal", "eeg", "meg", "tractography", "computational anatomy"]):
                return "B-medical"
            return "B-generic"
        if has_language_signal(text_lower):
            return "A-language"
        if any(k in text_lower for k in ["generative", "diffusion", "audio", "music", "multimodal", "foundation model", "flow matching", "normalizing flow", "probabilistic", "bayesian", "inverse problem", "neural ode", "representation learning", "image generation", "video generation", "3d", "vision", "image"]):
            return "A-generative"
        return "A-generic"
    language = has_language_signal(text_lower)
    generative = any(k in text_lower for k in ["generative", "diffusion", "audio", "music", "multimodal", "foundation model", "flow matching", "image generation", "video generation", "3d"])
    distributed = any(k in text_lower for k in ["federated", "fédéré", "privacy", "distributed", "distribué", "decentralized", "non-iid", "robust aggregation"])
    medical = any(k in text_lower for k in ["medical imag", "imagery", "médical", "santé", "oncolog", "mri", "x-ray", "radiolog", "clinical", "hospital", "disease", "pathology", "biomedical", "healthcare ai"])
    if distributed:
        explicit_a = ["diffusion", "generative", "flow matching", "normalizing flow", "image generation", "video generation", "audio", "speech", "nlp", "language model", "llm", "text generation"]
        distributed_terms = ["federated", "fédéré", "distributed", "distribué", "decentralized", "non-iid", "privacy"]
        first_a = min((text_lower.find(k) for k in explicit_a if k in text_lower), default=10**9)
        first_b = min((text_lower.find(k) for k in distributed_terms if k in text_lower), default=10**9)
        if first_a < first_b:
            return "A-language" if language else "A-generative"
        return "B-distributed"
    if medical:
        if language:
            return "A-language"
        if generative:
            return "A-generative"
        return "B-medical"
    if language:
        return "A-language"
    if generative:
        return "A-generative"
    return "A-generic"

def has_specific_routing(prof):
    route = resolve_lead_track(prof)
    return route not in {"A-generic", "B-generic"}

def format_email_content(prof, variant_idx=None, language=None):
    """
    Builds full subject and body with:
    - Smart Research Connection Engine
    - 3 Anti-Spam structural variants
    - Bilingual French/English auto-selection
    """
    country = prof.get("country", "")
    uni = prof.get("university", "")
    name = prof.get("name", "")
    last_name = polite_surname(name)
    route = resolve_lead_track(prof)
    # A reviewed CRM connection is authoritative when the directory's coarse
    # AB/A label disagrees with the narrative selected for the email. This
    # prevents a medical/federated paragraph from receiving a generative
    # subject (and vice versa) for hand-enriched records.
    reviewed_text = (prof.get("proposed_connection") or prof.get("custom_connection") or "").lower()
    if route in {"A-generic", "A-language", "A-generative"} and re.search(
        r"federated chest|federated medical|federated work|classificateur fédéré|travail fédéré|radiographies thoraciques",
        reviewed_text,
        re.I,
    ) and not re.search(r"diffusion|generative|llada|diffusionbert|normalizing flow|décodage par blocs", reviewed_text, re.I):
        route = "B-medical"
    elif route.startswith("B-") and re.search(
        r"diffusion|generative|llada|diffusionbert|normalizing flow|décodage par blocs",
        reviewed_text,
        re.I,
    ) and not re.search(r"federated chest|federated medical|federated work|classificateur fédéré|travail fédéré|radiographies thoraciques", reviewed_text, re.I):
        route = "A-generative"
    track = "B" if route.startswith("B-") else "A"

    auto_french = (country == "France") or (country == "Canada" and any(q in uni for q in ["Montréal", "Laval", "Sherbrooke", "Polytechnique", "ÉTS", "UQAM", "Moncton", "Mila"]))
    is_french = auto_french if language in (None, "auto") else language == "fr"

    if variant_idx is None:
        variant_idx = variant_index(prof)

    connection_paragraph = build_smart_connection(prof, is_french=is_french)

    if is_french:
        if track == "B":
            subject_options = [
                f"Candidature Stage PFE Recherche — Apprentissage Fédéré & Vision Médicale — Dès février 2027",
                f"Stage PFE Recherche — Apprentissage Fédéré en Santé — Disponible dès février 2027",
                f"Candidature PFE — Vision Médicale & Apprentissage Fédéré — Dès février 2027"
            ]
            intro_variants = [
                f"Je suis Omar Safi, élève-ingénieur en informatique à l'ISIMS (Tunisie, diplôme 2027). Dès février 2027, je cherche un projet de stage de fin d'études (PFE) financé de 4 à 6 mois dans votre équipe à {uni}, avec l'objectif de poursuivre en doctorat financé après le stage.",
                f"Je suis Omar Safi, élève-ingénieur en informatique à l'ISIMS (Tunisie, promotion 2027). Je cherche un stage de fin d'études (PFE) financé d'au moins 4 mois dans votre laboratoire à {uni}, à partir de février 2027, avec une perspective de doctorat financé.",
                f"Je suis Omar Safi, étudiant en cycle ingénieur informatique à l'ISIMS (Tunisie, diplôme 2027). Je souhaite effectuer un stage de fin d'études (PFE) financé de 4 à 6 mois dans votre équipe à {uni} dès février 2027, avec l'ambition de continuer en doctorat financé."
            ]
        else:
            subject_options = [
                f"Candidature Stage PFE Recherche — Modèles de Diffusion & IA Générative — Dès février 2027",
                f"Stage PFE Recherche — Modèles Génératifs de Diffusion — Disponible dès février 2027",
                f"Candidature PFE — Diffusion Discrète & IA Générative — Dès février 2027"
            ]
            intro_variants = [
                f"Je suis Omar Safi, élève-ingénieur en informatique à l'ISIMS (Tunisie, diplôme 2027). Dès février 2027, je cherche un projet de stage de fin d'études (PFE) financé de 4 à 6 mois dans votre équipe à {uni}, avec l'objectif de poursuivre en doctorat financé après le stage.",
                f"Je suis Omar Safi, élève-ingénieur en informatique à l'ISIMS (Tunisie, promotion 2027). Je cherche un stage de fin d'études (PFE) financé d'au moins 4 mois dans votre laboratoire à {uni}, à partir de février 2027, avec une perspective de doctorat financé.",
                f"Je suis Omar Safi, étudiant en cycle ingénieur informatique à l'ISIMS (Tunisie, diplôme 2027). Je souhaite effectuer un stage de fin d'études (PFE) financé de 4 à 6 mois dans votre équipe à {uni} dès février 2027, avec l'ambition de continuer en doctorat financé."
            ]

        subject = subject_options[variant_idx % len(subject_options)]
        intro = intro_variants[variant_idx % len(intro_variants)]

    else:
        # English variants
        if track == "B":
            subject_options = [
                f"Final-Year Research Internship (PFE) — Federated Learning & Medical AI — Available from Feb. 2027 onward",
                f"Research Internship (PFE) — Distributed ML & Healthcare AI — Available from Feb. 2027 onward",
                f"Final-Year Research Project (PFE) — Medical AI & Federated Learning — Available from Feb. 2027 onward"
            ]
            intro_variants = [
                f"I am Omar Safi, a Computer Science Engineering student at ISIMS, Tunisia, graduating in 2027. From February 2027 onward, I am seeking a funded four-to-six-month end-of-studies internship project (PFE) in your group at {uni}, with the goal of pursuing a funded PhD after the internship.",
                f"I am Omar Safi, a final-year Computer Science Engineering student at ISIMS, Tunisia (graduating 2027). I seek a funded end-of-studies internship project (PFE) of at least four months in your group at {uni}, from February 2027 onward, with the goal of pursuing a funded PhD after the internship.",
                f"I am Omar Safi, a Computer Science Engineering student at ISIMS in Tunisia (graduating in 2027). From February 2027 onward, I am seeking a funded four-to-six-month end-of-studies research internship (PFE) in your team at {uni}, with the goal of pursuing a funded PhD."
            ]
        else:
            subject_options = [
                f"Final-Year Research Internship (PFE) — Diffusion Models & Generative AI — Available from Feb. 2027 onward",
                f"Research Internship (PFE) — Discrete Diffusion & Generative Modeling — Available from Feb. 2027 onward",
                f"Final-Year Research Project (PFE) — Generative Diffusion Models — Available from Feb. 2027 onward"
            ]
            intro_variants = [
                f"I am Omar Safi, a Computer Science Engineering student at ISIMS, Tunisia, graduating in 2027. From February 2027 onward, I am seeking a funded four-to-six-month end-of-studies internship project (PFE) in your group at {uni}, with the goal of pursuing a funded PhD after the internship.",
                f"I am Omar Safi, a final-year Computer Science Engineering student at ISIMS, Tunisia (graduating 2027). I seek a funded end-of-studies internship project (PFE) of at least four months in your group at {uni}, from February 2027 onward, with the goal of pursuing a funded PhD after the internship.",
                f"I am Omar Safi, a Computer Science Engineering student at ISIMS in Tunisia (graduating in 2027). From February 2027 onward, I am seeking a funded four-to-six-month end-of-studies research internship (PFE) in your team at {uni}, with the goal of pursuing a funded PhD."
            ]

        subject = subject_options[variant_idx % len(subject_options)]
        intro = intro_variants[variant_idx % len(intro_variants)]

    evidence = prof.get("evidence_url") or prof.get("portfolio_url") or prof.get("github")
    evidence_line = f"\nDétails de recherche : {evidence}" if evidence and is_french else (f"\nResearch details: {evidence}" if evidence else "")

    # Keep the project ask low-friction while stating the intended internship
    # to funded-PhD trajectory explicitly.
    if is_french:
        ask_options = [
            "Je souhaiterais contribuer à un projet en cours ou à venir dans ce domaine. Accueillez-vous actuellement des stagiaires de recherche ?",
            "Un projet en cours ou à venir dans votre équipe pourrait-il correspondre à ce profil ?",
            "Mon profil pourrait-il être utile à un projet de recherche à venir dans votre équipe ?",
        ]
    else:
        ask_options = [
            "I would be interested in contributing to an ongoing or upcoming project in this area. Are you currently considering research interns?",
            "Could there be an ongoing or upcoming project in your group where this background would be useful?",
            "Would you consider my profile for a research internship on an upcoming project in this area?",
        ]

    ask = ask_options[variant_idx % len(ask_options)]
    if is_french:
        body = f"""Madame, Monsieur le Professeur {last_name},

{intro}

{connection_paragraph}

{ask}{evidence_line}

CV joint.

Bien cordialement,

Omar Safi
Élève-Ingénieur en Informatique — ISIMS Sfax, Tunisie
Email : omarsafi.contact@gmail.com"""
    else:
        body = f"""Dear Professor {last_name},

{intro}

{connection_paragraph}

{ask}{evidence_line}

I have attached my CV.

Best regards,

Omar Safi
Computer Science Engineering — ISIMS Sfax, Tunisia
Email: omarsafi.contact@gmail.com"""

    return subject, body

def format_followup_content(prof, language=None):
    """Generates a polite, track-tailored follow-up message 10-14 days later."""
    country = prof.get("country", "")
    uni = prof.get("university", "")
    name = prof.get("name", "")
    last_name = polite_surname(name)
    auto_french = (country == "France") or (country == "Canada" and any(q in uni for q in ["Montréal", "Laval", "Sherbrooke", "Polytechnique", "ÉTS", "UQAM", "Moncton", "Mila"]))
    is_french = auto_french if language in (None, "auto") else language == "fr"

    # Remind with the ONE result most likely to match how the PI triages people,
    # instead of restating both tracks regardless of fit.
    if resolve_lead_track(prof).startswith("B-"):
        capability_en = "My background in federated learning, non-IID training, and medical computer vision remains directly relevant to applied projects in your group."
        capability_fr = "Mon expérience en apprentissage fédéré, en entraînement non-IID et en vision médicale reste directement pertinente pour les projets appliqués de votre équipe."
    else:
        capability_en = "My background in discrete and continuous diffusion, normalizing flows, and efficient generative modeling remains relevant to projects in your area."
        capability_fr = "Mon expérience en diffusion discrète et continue, en flux normalisants et en modélisation générative efficace reste pertinente pour vos projets."

    if is_french:
        subject = f"Re: Candidature Stage de Recherche — Disponible dès fév. 2027 — Omar Safi"
        body = f"""Madame, Monsieur le Professeur {last_name},

Je me permets de revenir vers vous concernant mon message au sujet d'un projet de stage de fin d'études (PFE) financé au sein de votre équipe à {uni}, avec l'objectif de poursuivre ensuite en doctorat financé ; je reste disponible à partir de février 2027.

Je comprends que votre agenda soit particulièrement chargé ; si le calendrier ou les effectifs actuels de votre laboratoire ne permettent pas d'accueil, je le comprendrai tout à fait.

{capability_fr}

Mon CV est joint.

En vous remerciant de nouveau pour votre attention.

Bien cordialement,

Omar Safi
Élève-Ingénieur en Informatique — ISIMS Sfax, Tunisie
Email : omarsafi.contact@gmail.com"""
    else:
        subject = f"Re: Research Internship Inquiry — Available from Feb. 2027 — Omar Safi"
        body = f"""Dear Professor {last_name},

I wanted to briefly follow up on my email about a funded end-of-studies internship project (PFE) in your group at {uni}, with the goal of pursuing a funded PhD afterward. I remain available from February 2027 onward.

I completely understand that schedules are full. If your laboratory does not have current openings or the timing is not right, a short note to that effect would be greatly appreciated.

{capability_en}

My CV remains attached.

Thank you again for your time and consideration.

Best regards,

Omar Safi
Computer Science Engineering — ISIMS Sfax, Tunisia
Email: omarsafi.contact@gmail.com"""

    return subject, body

def audit_message(prof, index=None):
    """Return deterministic quality findings for one generated initial email."""
    variant_idx = variant_index(prof) if index is None else index % 3
    subject, body = format_email_content(prof, variant_idx=variant_idx)
    last_name = polite_surname(prof.get("name") or "Professor")
    lowered = body.lower()
    issues = []
    if not re.search(rf"professor\s+{re.escape(last_name.lower())}|professeur\s+{re.escape(last_name.lower())}", lowered):
        issues.append("greeting")
    if len(body.split()) > 145:
        issues.append("over_145_words")
    if len(body.split()) < 95:
        issues.append("under_95_words")
    if re.search(r"15-minute|15 minutes|brief conversation|bref échange", body, re.I):
        issues.append("meeting_cta")
    if re.search(r"pioneer at|expert in|researcher at|^and ", body, re.I):
        issues.append("alignment_prefix")
    if not re.search(r"I have attached my CV|CV joint|Vous trouverez mon CV", body):
        issues.append("cv_reference")
    if not re.search(r"funded[^.\n]{0,55}(?:internship|opportunity|position|end-of-studies)|(?:stage|projet de stage)[^.\n]{0,35}financ[ée]", body, re.I):
        issues.append("funding_preference")
    if not re.search(r"funded PhD|doctorat financé", body, re.I):
        issues.append("doctoral_trajectory")
    if re.search(r"TOEFL|110/120|CEFR C1|niveau C1 du CECRL", body, re.I):
        issues.append("toefl_in_email")
    if re.search(r"1\.54\s*[x×]", body, re.I) and not re.search(r"(?:measured|mesuré|mesurée|mesuré de).*1\.54\s*[x×]|1\.54\s*[x×].*(?:inference speedup|sampling speedup|plus rapide|faster|wall-clock|temps mur)", body, re.I):
        issues.append("unqualified_speedup")
    if re.search(r"Under PyTorch", body, re.I):
        issues.append("unnatural_pytorch_phrase")
    if not re.search(r"from February 2027(?: onward)?|available from February 2027|with availability from February 2027|dès février 2027|à partir de février 2027|February 2027 or later|février 2027 ou ultérieurement", body, re.I):
        issues.append("availability_wording")
    return {
        "id": prof.get("id"),
        "name": prof.get("name"),
        "university": prof.get("university"),
        "track": prof.get("track"),
        "subject": subject,
        "word_count": len(body.split()),
        "issues": issues,
        "body": body,
    }

def run_audit(output_path=None):
    """Audit the exact CRM-enriched messages used by automatic dispatch."""
    state = load_state()
    results = [audit_message(enrich_professor(p, state)) for p in load_professors()]
    issue_counts = {}
    for result in results:
        for issue in result["issues"]:
            issue_counts[issue] = issue_counts.get(issue, 0) + 1
    clean = sum(1 for result in results if not result["issues"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(results),
        "clean": clean,
        "clean_rate": round(clean / len(results) * 100, 2) if results else 0,
        "issue_counts": issue_counts,
        "messages": results,
    }
    if output_path:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        print(f"Audit report written to {output_path}")
    print("\nLabCompass Message Audit")
    print(f"  Messages checked: {len(results):,}")
    print(f"  Clean messages:   {clean:,} ({report['clean_rate']:.1f}%)")
    if issue_counts:
        for issue, count in sorted(issue_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"  {issue:18} {count:,}")
    else:
        print("  No quality findings.")
    examples = [result for result in results if result["issues"]][:5]
    for result in examples:
        print(f"  Example: {result['name']} -> {', '.join(result['issues'])}")
    return report

def check_local_time(country, tz_name=None):
    """Return recipient time and whether it is Mon-Fri, 08:30-11:30 local."""
    now_utc = datetime.now(timezone.utc)
    zone_name = tz_name or COUNTRY_TIMEZONES.get(country)
    try:
        prof_time = now_utc.astimezone(ZoneInfo(zone_name)) if zone_name else now_utc
    except (ZoneInfoNotFoundError, ValueError):
        offset = COUNTRY_UTC_OFFSETS.get(country, 0)
        prof_time = now_utc + timedelta(hours=offset)
    
    hour = prof_time.hour
    weekday = prof_time.weekday() # 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
    
    is_business_day = weekday in [0, 1, 2, 3, 4]
    minutes = prof_time.hour * 60 + prof_time.minute
    is_prime_hours = 8 * 60 + 30 <= minutes <= 11 * 60 + 30

    return prof_time, is_business_day and is_prime_hours, is_business_day

def timezone_for_professor(prof):
    """Resolve an explicit, university-hinted, or country fallback timezone."""
    explicit = prof.get("timezone")
    if explicit:
        return explicit
    text = " ".join(str(prof.get(k, "")) for k in ("university", "department", "lab")).lower()
    for hint, zone in UNIVERSITY_TIMEZONE_HINTS.items():
        if hint in text:
            return zone
    return COUNTRY_TIMEZONES.get(prof.get("country"))

def next_local_send_time(prof, now_utc=None, allowed_weekdays=(1, 2, 3), not_before_date=None):
    """Return the next allowed 08:30 local slot (or current slot if 08:30 passed today on a weekday) as an aware UTC datetime."""
    now_utc = now_utc or datetime.now(timezone.utc)
    zone_name = timezone_for_professor(prof)
    local_zone = None
    try:
        local_zone = ZoneInfo(zone_name) if zone_name else timezone(timedelta(hours=COUNTRY_UTC_OFFSETS.get(prof.get("country"), 0)))
        local_now = now_utc.astimezone(local_zone)
    except (ZoneInfoNotFoundError, ValueError):
        local_zone = timezone(timedelta(hours=COUNTRY_UTC_OFFSETS.get(prof.get("country"), 0)))
        local_now = now_utc.astimezone(local_zone)

    first_date = max(local_now.date(), not_before_date) if not_before_date else local_now.date()

    # If today is an allowed weekday, and 08:30 local has already passed today, send today (now) instead of deferring to tomorrow
    if first_date == local_now.date() and first_date.weekday() in allowed_weekdays:
        candidate_today = datetime.combine(first_date, datetime.min.time(), tzinfo=local_zone).replace(hour=8, minute=30)
        if local_now >= candidate_today:
            return now_utc
        else:
            return candidate_today.astimezone(timezone.utc)

    candidate = datetime.combine(first_date, datetime.min.time(), tzinfo=local_zone).replace(hour=8, minute=30)
    for _ in range(8):
        if candidate.weekday() in allowed_weekdays and candidate >= local_now:
            return candidate.astimezone(timezone.utc)
        candidate += timedelta(days=1)
    return now_utc

def build_send_schedule(batch, now_utc=None, allowed_weekdays=(1, 2, 3), not_before_date=None):
    """Build a deterministic recipient-local schedule for a batch.

    Each professor is assigned the next allowed weekday 08:30 local slot. Contacts
    landing on the exact same UTC slot are staggered by two minutes so the
    batch does not produce a burst from one account.
    """
    now_utc = now_utc or datetime.now(timezone.utc)
    schedule = {}
    collisions = {}
    slot = lambda item: next_local_send_time(item, now_utc, allowed_weekdays, not_before_date)
    for prof in sorted(batch, key=lambda item: (slot(item), str(item.get("id", "")))):
        base = slot(prof)
        offset = collisions.get(base, 0)
        schedule[str(prof["id"])] = base + timedelta(minutes=2 * offset)
        collisions[base] = offset + 1
    return schedule

def balanced_candidate_batch(candidates, limit, per_university_limit=2, rotation_seed=""):
    """Select a stable mixed batch across tier, track, and region."""
    uni_totals = Counter((prof.get("university") or "Unknown").strip().lower() for prof in candidates)
    buckets = defaultdict(deque)
    for prof in sorted(candidates, key=lambda p: (-uni_totals[(p.get("university") or "Unknown").strip().lower()], automatic_candidate_rank(p))):
        key = (str(prof.get("tier", "")), str(prof.get("track", "")), str(prof.get("region", "")))
        buckets[key].append(prof)

    tier_order = {"S": 0, "1": 1, "Tier 1": 1, "2": 2, "Tier 2": 2}
    keys = sorted(buckets, key=lambda key: (tier_order.get(key[0], 9), key[1], key[2]))
    # Rotate only within equal-priority tiers. This keeps Tier S first while
    # varying the track/region mix from day to day.
    grouped = []
    for tier in ("S", "1", "2"):
        tier_keys = [key for key in keys if key[0] in {tier, f"Tier {tier}"}]
        if tier_keys:
            digest = hashlib.sha256(f"{rotation_seed}:{tier}".encode("utf-8")).hexdigest()
            offset = int(digest[:8], 16) % len(tier_keys)
            grouped.extend(tier_keys[offset:] + tier_keys[:offset])
    keys = grouped

    selected = []
    university_counts = defaultdict(int)
    while len(selected) < limit:
        made_progress = False
        for key in keys:
            bucket = buckets[key]
            while bucket:
                prof = bucket.popleft()
                university = (prof.get("university") or "Unknown").strip().lower()
                if university_counts[university] >= per_university_limit:
                    continue
                selected.append(prof)
                university_counts[university] += 1
                made_progress = True
                break
            if len(selected) >= limit:
                break
        if not made_progress:
            break
    return selected

def proportional_tier_batch(candidates, limit, per_university_limit=2, rotation_seed="", days_left=None):
    """Select a mixed batch whose tier quotas mirror the remaining inventory while maximizing university diversity."""
    if not candidates or limit <= 0:
        return []
    uni_totals = Counter((p.get("university") or "Unknown").strip().lower() for p in candidates)
    effective_days = days_left if days_left and days_left > 0 else max(1, math.ceil(len(candidates) / limit))

    tier_groups = defaultdict(list)
    for prof in candidates:
        tier_groups[str(prof.get("tier", ""))].append(prof)
    tiers = [tier for tier in ("S", "1", "2") if tier_groups.get(tier)]
    total = sum(len(tier_groups[tier]) for tier in tiers)
    quotas = {tier: min(len(tier_groups[tier]), (limit * len(tier_groups[tier])) // total) for tier in tiers}
    remaining = limit - sum(quotas.values())
    for tier in sorted(tiers, key=lambda item: (-(limit * len(tier_groups[item]) / total - quotas[item]), item)):
        if remaining <= 0:
            break
        if quotas[tier] < len(tier_groups[tier]):
            quotas[tier] += 1
            remaining -= 1

    # Preserve the tier quotas while enforcing maximum university diversity.
    selected = []
    university_counts = defaultdict(int)
    tier_queues = {}
    for tier in tiers:
        sorted_tier = sorted(tier_groups[tier], key=lambda p: (
            -(uni_totals[(p.get("university") or "Unknown").strip().lower()] > effective_days),
            -uni_totals[(p.get("university") or "Unknown").strip().lower()],
            automatic_candidate_rank(p)
        ))
        ordered = balanced_candidate_batch(
            sorted_tier, len(sorted_tier), per_university_limit=10**9,
            rotation_seed=f"{rotation_seed}:{tier}"
        )
        tier_queues[tier] = deque(ordered)

    # Pass 1: Strict 1-per-university selection (or 2 if school inventory exceeds remaining days)
    for tier in tiers:
        target = quotas[tier]
        deferred = deque()
        while target and tier_queues[tier]:
            prof = tier_queues[tier].popleft()
            university = (prof.get("university") or "Unknown").strip().lower()
            allowed = min(per_university_limit, 2 if uni_totals[university] > effective_days else 1)
            if university_counts[university] >= allowed:
                deferred.append(prof)
                continue
            selected.append(prof)
            university_counts[university] += 1
            target -= 1
        tier_queues[tier].extend(deferred)

    # Pass 2: Secondary fill for any tier that fell short, still respecting single-school preference
    if len(selected) < limit:
        for tier in tiers:
            deferred = deque()
            while len(selected) < limit and tier_queues[tier]:
                prof = tier_queues[tier].popleft()
                university = (prof.get("university") or "Unknown").strip().lower()
                allowed = min(per_university_limit, 2 if uni_totals[university] > effective_days else 1)
                if university_counts[university] >= allowed:
                    deferred.append(prof)
                    continue
                selected.append(prof)
                university_counts[university] += 1
            tier_queues[tier].extend(deferred)

    # Pass 3: Fallback up to per_university_limit to reach full batch limit
    if len(selected) < limit:
        for tier in tiers:
            while len(selected) < limit and tier_queues[tier]:
                prof = tier_queues[tier].popleft()
                university = (prof.get("university") or "Unknown").strip().lower()
                if university_counts[university] >= per_university_limit:
                    continue
                selected.append(prof)
                university_counts[university] += 1

    return selected

def business_days_between(start_date, end_date):
    if end_date < start_date:
        return 0
    return sum((start_date + timedelta(days=i)).weekday() < 5
               for i in range((end_date - start_date).days + 1))

def parse_campaign_date(value, flag_name):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise SystemExit(f"❌ {flag_name} must use YYYY-MM-DD format.")

def wait_until_utc(target_utc):
    """Wait interruptibly until a scheduled send time, reporting long waits."""
    while True:
        remaining = (target_utc - datetime.now(timezone.utc)).total_seconds()
        if remaining <= 0:
            return
        if remaining > 60:
            print(f"⏳ Next scheduled send in {int(remaining // 60)}m {int(remaining % 60):02d}s ({target_utc.astimezone().strftime('%H:%M %Z')})")
        time.sleep(min(30, max(1, remaining)))

def format_professor_schedule_time(prof, target_utc):
    """Format a scheduled instant in the recipient's resolved local zone."""
    zone_name = timezone_for_professor(prof)
    try:
        local_time = target_utc.astimezone(ZoneInfo(zone_name)) if zone_name else target_utc
    except (ZoneInfoNotFoundError, ValueError):
        offset = COUNTRY_UTC_OFFSETS.get(prof.get("country"), 0)
        local_time = target_utc.astimezone(timezone(timedelta(hours=offset)))
    return local_time.strftime("%Y-%m-%d %H:%M %Z")

def attach_file(msg, file_path, display_name):
    if not os.path.exists(file_path):
        print(f"⚠️  Warning: Attachment not found at {file_path}")
        return False
    with open(file_path, "rb") as f:
        part = MIMEBase("application", "pdf")
        part.set_payload(f.read())
    encoders.encode_base64(part)
    part.add_header("Content-Disposition", f'attachment; filename="{display_name}"')
    msg.attach(part)
    return True

def ensure_smtp_connection(server, sender_email, sender_password):
    """Ensure an active, authenticated SMTP connection, reconnecting if dropped or idle."""
    if server is not None:
        try:
            status = server.noop()[0]
            if status == 250:
                return server
        except Exception:
            try:
                server.quit()
            except Exception:
                pass
            server = None

    for attempt in range(1, 4):
        try:
            print(f"🚀 Connecting to {SMTP_SERVER}...")
            new_server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30)
            new_server.starttls()
            new_server.login(sender_email, sender_password)
            print("✅ SMTP Authentication successful.\n")
            return new_server
        except Exception as e:
            print(f"⚠️ SMTP Connection attempt {attempt} failed: {e}")
            time.sleep(2)
    raise ConnectionError("Failed to establish authenticated SMTP connection after 3 attempts.")

def send_single_email(server, sender_email, recipient_email, subject, body, cv_path, toefl_path=None):
    msg = MIMEMultipart()
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg["Reply-To"] = sender_email
    msg["X-LabCompass-Version"] = "2"
    msg.attach(MIMEText(body, "plain", "utf-8"))
    attach_file(msg, cv_path, "Omar_Safi_CV.pdf")
    if toefl_path:
        attach_file(msg, toefl_path, "TOEFL_iBT_Score_Report_Omar_Safi.pdf")
    server.send_message(msg)
    return True

def print_stats():
    """Prints live campaign statistics"""
    all_profs = load_professors()
    state = load_state()
    sent_history = load_sent_history()
    
    total = len(all_profs)
    contacted_count = len(sent_history)
    
    replies_positive = sum(1 for s in state.values() if s.get("status") in ["positive", "replied_positive", "interview", "accepted", "offer"])
    replies_negative = sum(1 for s in state.values() if s.get("status") in ["declined", "rejected"])
    reply_statuses = {"replied_positive", "replied_neutral", "interview", "offer", "rejected", "declined", "reply_received"}
    total_replies = sum(1 for s in state.values() if s.get("status") in reply_statuses)
    
    now = datetime.now()
    followups_due = 0
    for entry in sent_history:
        if not entry.get("followup_sent", False):
            ts = entry.get("timestamp")
            if ts:
                try:
                    sent_dt = datetime.fromisoformat(ts)
                    days_elapsed = (now - sent_dt).days
                    if FOLLOWUP_MIN_DAYS <= days_elapsed <= FOLLOWUP_MAX_DAYS:
                        id_str = str(entry.get("id"))
                        if state.get(id_str, {}).get("status") in ["sent", "email_sent", "not_contacted", None]:
                            followups_due += 1
                except Exception:
                    pass

    reply_rate = (total_replies / contacted_count * 100) if contacted_count > 0 else 0.0

    print(f"\n=======================================================")
    print(f"📊  LabCompass Global Campaign Intelligence Dashboard")
    print(f"=======================================================")
    print(f"  🌍 Total Database:             {total:,} Verified AI Professors")
    print(f"  📬 Total Emails Sent:           {contacted_count:,}")
    print(f"  ⏳ Awaiting First Reply:       {max(0, contacted_count - total_replies):,}")
    print(f"  🔔 Follow-ups Currently Due:   {followups_due} (10-14 days with no reply)")
    print(f"  💬 Total Replies Received:     {total_replies}")
    print(f"  🎉 Positive / Interview Leads: {replies_positive}")
    print(f"  📈 Campaign Response Rate:     {reply_rate:.1f}%")
    print(f"=======================================================\n")

def main():
    parser = argparse.ArgumentParser(description="LabCompass High-Conversion Cold Outreach Engine")
    parser.add_argument("--test", type=str, help="Send a test email to the specified address")
    parser.add_argument("--region", type=str, choices=["Canada", "Europe", "Asia-Pacific", "Middle East"], help="Filter by region")
    parser.add_argument("--country", type=str, help="Filter by country (e.g., Singapore, Canada, France, UK)")
    parser.add_argument("--tier", type=str, choices=["S", "1", "2"], help="Filter by tier")
    parser.add_argument("--track", type=str, choices=["A", "B", "AB"], help="Filter by track")
    parser.add_argument("--language", choices=["auto", "en", "fr"], default="auto",
                        help="Force correspondence language instead of country-based auto-detection")
    parser.add_argument("--ids", type=str, default="",
                        help="Comma-separated professor IDs to restrict dispatch to (e.g. --ids 8,53,506,529)")
    parser.add_argument("--limit", type=int, default=50, help="Maximum number of emails to send (default: 50; scheduled mode computes the campaign quota)")
    parser.add_argument("--dry-run", action="store_true", help="Preview generated emails without sending")
    parser.add_argument("--interactive", action="store_true", help="Pause before each send to allow custom text edits")
    parser.add_argument("--follow-up", action="store_true", help="Send polite follow-ups to contacts from 10-14 days ago")
    parser.add_argument("--ignore-timing", action="store_true", help="Ignore local timezone optimal window warnings")
    parser.add_argument("--window-only", action="store_true", help="Only dispatch initial emails when recipient local time is Mon-Fri 08:30-11:30")
    parser.add_argument("--scheduled", action="store_true", help="Automatically schedule the selected batch for the next Mon-Fri 08:30 local window; no IDs required")
    parser.add_argument("--campaign-start", default="2026-08-27", help="Start date for automatic campaign quota (YYYY-MM-DD)")
    parser.add_argument("--campaign-end", default="2026-09-30", help="End date for automatic campaign quota (YYYY-MM-DD)")
    parser.add_argument("--stats", action="store_true", help="Display campaign metrics and exit")
    parser.add_argument("--audit", action="store_true", help="Audit every generated initial email without sending")
    parser.add_argument("--audit-json", type=str, help="Write the full message audit report to JSON")
    parser.add_argument("--cv", type=str, default=CV_DEFAULT_PATH, help="Path to CV PDF")
    parser.add_argument("--toefl", type=str, default=TOEFL_DEFAULT_PATH, help="Path to TOEFL Score PDF")
    parser.add_argument("--attach-toefl", action="store_true", help="Attach the official TOEFL PDF in addition to the CV")
    parser.add_argument("--allow-unreviewed", action="store_true", help="Allow Tier S contacts without evidence metadata to send automatically")
    parser.add_argument("--daily-limit", type=int, default=50, help="Maximum initial emails per calendar day (default: 50)")
    parser.add_argument("--university-daily-limit", type=int, default=2,
                        help="Maximum contacts from one university in an automatic batch (default: 2)")
    parser.add_argument("--delay-min", type=int, default=10, help="Minimum delay between sends (seconds)")
    parser.add_argument("--delay-max", type=int, default=22, help="Maximum delay between sends (seconds)")
    args = parser.parse_args()

    forced_language = None if args.language == "auto" else args.language

    if args.stats:
        print_stats()
        return

    if args.audit or args.audit_json:
        run_audit(args.audit_json)
        return

    # Verify attachments
    print(f"📄 Checking CV PDF: {args.cv} [{'EXISTS' if os.path.exists(args.cv) else 'MISSING'}]")
    if args.attach_toefl:
        print(f"📄 Checking TOEFL PDF: {args.toefl} [{'EXISTS' if os.path.exists(args.toefl) else 'MISSING'}]")

    if not os.path.exists(args.cv) or (args.attach_toefl and not os.path.exists(args.toefl)):
        print("❌ Error: Attachment files missing.")
        sys.exit(1)

    toefl_attachment = args.toefl if args.attach_toefl else None
    suppression = load_suppression_list()

    sender_email = os.getenv("SENDER_EMAIL")
    sender_password = os.getenv("SENDER_PASSWORD")

    # TEST MODE
    if args.test:
        if not sender_email or not sender_password:
            print("❌ SENDER_EMAIL and SENDER_PASSWORD required in .env or environment.")
            sys.exit(1)
        sample_prof = {
            "id": 9999,
            "name": "Prof. Xinchao Wang",
            "university": "National University of Singapore",
            "country": "Singapore",
            "track": "A",
            "alignment": "Leading expert in non-autoregressive generative models, model compression, discrete diffusion models, and multimodal learning."
        }
        subject, body = format_email_content(sample_prof, variant_idx=0)
        print(f"\n==================== [TEST EMAIL PREVIEW] ====================")
        print(f"To: {args.test}\nSubject: {subject}\n\nBody:\n{body}")
        print(f"Attachments: Omar_Safi_CV.pdf, TOEFL_iBT_Score_Report_Omar_Safi.pdf")
        print(f"==============================================================\n")
        try:
            print(f"🚀 Connecting to {SMTP_SERVER}:{SMTP_PORT}...")
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
            server.starttls()
            server.login(sender_email, sender_password)
            send_single_email(server, sender_email, args.test, subject, body, args.cv, toefl_attachment)
            server.quit()
            print(f"✅ Success! Test email delivered to {args.test}")
        except Exception as e:
            print(f"❌ Failed: {e}")
        return

    # FOLLOW UP MODE
    if args.follow_up:
        all_profs_map = {str(p["id"]): p for p in load_professors()}
        state = load_state()
        sent_history = load_sent_history()
        now = datetime.now()

        followup_candidates = []
        for entry in sent_history:
            if entry.get("followup_sent", False):
                continue
            ts = entry.get("timestamp")
            if not ts:
                continue
            try:
                sent_dt = datetime.fromisoformat(ts)
                days_elapsed = (now - sent_dt).days
                if FOLLOWUP_MIN_DAYS <= days_elapsed <= FOLLOWUP_MAX_DAYS:
                    id_str = str(entry.get("id"))
                    current_status = state.get(id_str, {}).get("status", "sent")
                    if current_status in ["sent", "email_sent", "not_contacted", None] and entry.get("followup_sent", False) is False:
                        prof = all_profs_map.get(id_str)
                        if prof:
                            prof = enrich_professor(prof, state)
                        if prof and prof.get("email", "").lower() not in suppression:
                            followup_candidates.append((prof, days_elapsed))
            except Exception:
                pass

        print(f"\n🔔 Found {len(followup_candidates)} professors eligible for follow-up ({FOLLOWUP_MIN_DAYS}-{FOLLOWUP_MAX_DAYS} days since contact)")
        # Keep follow-ups separate from the initial daily cap, but bounded so a
        # backlog cannot create an unexpectedly large second campaign.
        followup_limit = min(args.limit, MAX_FOLLOWUPS_PER_DAY)
        batch_fu = followup_candidates[:followup_limit]
        print(f"📦 Follow-Up Batch Size: {len(batch_fu)}\n")

        if not batch_fu:
            print("No follow-ups currently due. Great job maintaining your pipeline!")
            return

        followup_schedule = build_send_schedule(
            [p for p, _ in batch_fu],
            allowed_weekdays=(0, 1, 2, 3, 4) if args.scheduled else (1, 2, 3),
        ) if args.scheduled else {}
        if args.scheduled:
            print("🗓️ Scheduled follow-up windows:")
            for p, _ in sorted(batch_fu, key=lambda item: followup_schedule[str(item[0]["id"])]):
                when = format_professor_schedule_time(p, followup_schedule[str(p["id"])])
                print(f"  {p['name']} ({p.get('country', '')}) -> {when} recipient local")
            print()

        if args.dry_run:
            print("🔍 [DRY RUN MODE] Printing follow-up previews:\n")
            preview_followups = sorted(batch_fu, key=lambda item: followup_schedule[str(item[0]["id"])] if args.scheduled else str(item[0]["id"]))
            for i, (p, days) in enumerate(preview_followups, 1):
                subj, bdy = format_followup_content(p, language=forced_language)
                print(f"--- Follow-up #{i}: {p['name']} ({p['university']}) — Sent {days} days ago ---")
                if args.scheduled:
                    print(f"Scheduled: {format_professor_schedule_time(p, followup_schedule[str(p['id'])])} recipient local")
                print(f"Recipient: {p['email']}\nSubject: {subj}\nBody:\n{bdy}\n")
            return

        if not sender_email or not sender_password:
            print("❌ SENDER_EMAIL and SENDER_PASSWORD required.")
            sys.exit(1)

        server = None
        if not args.scheduled:
            print(f"🚀 Initializing SMTP connection for Follow-ups...")
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
            server.starttls()
            server.login(sender_email, sender_password)

        sent_count = 0
        send_followups = sorted(batch_fu, key=lambda item: followup_schedule[str(item[0]["id"])] if args.scheduled else str(item[0]["id"]))
        for i, (p, days) in enumerate(send_followups, 1):
            if args.scheduled:
                target_time = followup_schedule[str(p["id"])]
                print(f"\n🗓️ {p['name']} scheduled for {format_professor_schedule_time(p, target_time)} recipient local")
                wait_until_utc(target_time)
                if server is None:
                    print(f"🚀 Initializing SMTP connection for Follow-ups...")
                    server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
                    server.starttls()
                    server.login(sender_email, sender_password)
            subj, bdy = format_followup_content(p, language=forced_language)
            print(f"[{i}/{len(batch_fu)}] Following up with {p['name']} <{p['email']}>...", end=" ")
            try:
                send_single_email(server, sender_email, p["email"], subj, bdy, args.cv, toefl_attachment)
                record_sent_email(p, sender_email, is_followup=True)
                print("✓ FOLLOW-UP SENT")
                sent_count += 1
            except Exception as e:
                print(f"✗ FAILED ({e})")

            if i < len(send_followups) and not args.scheduled:
                delay = random.randint(args.delay_min, args.delay_max)
                print(f"⏳ Sleeping {delay}s...")
                time.sleep(delay)

        if server is not None:
            server.quit()
        print(f"\n🎉 Follow-up batch complete! Successfully dispatched: {sent_count}")
        return

    # REGULAR BATCH OUTREACH MODE
    all_profs = load_professors()
    state = load_state()
    sent_history = load_sent_history()
    already_sent_emails = {entry["email"].strip().lower() for entry in sent_history if entry.get("email")}
    sent_today = sum(1 for entry in sent_history if entry.get("timestamp", "")[:10] == datetime.now().date().isoformat() and not entry.get("followup_sent", False))

    candidates = []
    id_filter = {x.strip() for x in args.ids.split(",") if x.strip()} if args.ids else None
    for p in all_profs:
        email = (p.get("email") or "").strip().lower()
        if not email or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            continue
        if email in suppression:
            continue
        id_str = str(p["id"])
        if id_filter is not None and id_str not in id_filter:
            continue
        prof_status = state.get(id_str, {}).get("status", "not_contacted")
        if prof_status != "not_contacted" or email in already_sent_emails:
            continue
        if args.region and p.get("region") != args.region:
            continue
        if args.country and p.get("country", "").lower() != args.country.lower():
            continue
        if args.tier and p.get("tier") != args.tier:
            continue
        if args.track and p.get("track") != args.track:
            continue
        if args.window_only and not args.scheduled:
            _, in_window, _ = check_local_time(p.get("country", ""), timezone_for_professor(p))
            if not in_window:
                continue
        current_crm = state.get(str(p["id"]), {})
        if current_crm.get("dispatchEligible") is False:
            print(f"🛑 Skipping dispatch-disabled contact: {p.get('name')}")
            continue
        if p.get("tier") == "S" and not args.allow_unreviewed and not args.interactive and not (
            p.get("evidence_url") or p.get("portfolio_url") or p.get("github") or p.get("proposed_connection")
            or current_crm.get("evidenceUrl") or current_crm.get("proposedConnection")
        ):
            print(f"🛑 Skipping Tier S contact without evidence metadata: {p.get('name')}")
            continue
        enriched = enrich_professor(p, state)
        if p.get("tier") in {"S", "1", "Tier 1"} and not args.allow_unreviewed and not args.interactive and not has_specific_routing(enriched) and not enriched.get("proposed_connection"):
            print(f"🛑 Skipping high-priority contact without a routed research connection: {p.get('name')}")
            continue
        candidates.append(enriched)

    # With no explicit IDs, use a stable quality-aware queue so every run
    # previews the strongest remaining contacts first.
    if id_filter is None:
        candidates.sort(key=automatic_candidate_rank)

    print(f"\n🎯 Targets Matching Filter: {len(candidates)} uncontacted professors")
    remaining_daily = max(0, args.daily_limit - sent_today)
    batch_limit = min(args.limit, remaining_daily)
    campaign_start = parse_campaign_date(args.campaign_start, "--campaign-start")
    campaign_end = parse_campaign_date(args.campaign_end, "--campaign-end")
    if args.scheduled and campaign_end >= campaign_start:
        today = datetime.now().date()
        effective_start = max(today, campaign_start)
        days_left = business_days_between(effective_start, campaign_end)
        if days_left <= 0:
            print(f"Campaign window has ended ({campaign_end.isoformat()}).")
            return
        # Pace the remaining queue evenly across the remaining business days.
        # --limit and --daily-limit remain hard ceilings.
        required_per_day = math.ceil(len(candidates) / days_left)
        batch_limit = min(remaining_daily, args.limit, required_per_day)
        print(f"📅 Campaign pacing: {days_left} business days remaining; target {required_per_day} initial emails/day to finish by {campaign_end.isoformat()}.")
    if id_filter is None:
        batch = proportional_tier_batch(
            candidates,
            batch_limit,
            per_university_limit=max(1, args.university_daily_limit),
            rotation_seed=datetime.now().date().isoformat(),
            days_left=days_left if 'days_left' in locals() else None,
        )
    else:
        batch = candidates[:batch_limit]
    if remaining_daily == 0:
        print(f"Daily initial-send limit reached ({args.daily_limit}). Use --stats or return tomorrow.")
        return
    print(f"📦 Batch Size to Dispatch: {len(batch)} emails\n")

    if not batch:
        print("No eligible candidates found.")
        return

    schedule = build_send_schedule(
        batch,
        allowed_weekdays=(0, 1, 2, 3, 4) if args.scheduled else (1, 2, 3),
        not_before_date=campaign_start if args.scheduled else None,
    ) if args.scheduled else {}
    if args.scheduled:
        print("🗓️ Scheduled local send windows:")
        for p in sorted(batch, key=lambda item: schedule[str(item["id"])]):
            when = format_professor_schedule_time(p, schedule[str(p["id"])])
            print(f"  {p['name']} ({p.get('country', '')}) -> {when} recipient local")
        print()

    # Check timezone timing
    if not args.ignore_timing and not args.dry_run and not args.scheduled:
        timing_warnings = []
        for p in batch:
            c = p.get("country", "")
            prof_time, is_prime, is_tue_thu = check_local_time(c, timezone_for_professor(p))
            if not is_prime:
                timing_warnings.append(f"• {p['name']} ({c}): Local time is {prof_time.strftime('%a %I:%M %p')} (Outside 8 AM - 12 PM window)")
        if timing_warnings:
            print("⏰ Timezone Intelligence Note:")
            for w in timing_warnings[:3]:
                print(f"  {w}")
            if len(timing_warnings) > 3:
                print(f"  ...and {len(timing_warnings) - 3} more.")
            print("  (Tip: weekday 8:30–11:30 AM recipient local time is the configured send window. Use --ignore-timing to dispatch now.)\n")

    if args.dry_run:
        print("🔍 [DRY RUN MODE] Printing high-conversion email previews:\n")
        preview_batch = sorted(batch, key=lambda item: schedule[str(item["id"])] if args.scheduled else str(item["id"]))
        for i, p in enumerate(preview_batch, 1):
            v_idx = variant_index(p)
            subj, bdy = format_email_content(p, variant_idx=v_idx, language=forced_language)
            print(f"==================================================")
            print(f"Target #{i}: {p['name']} ({p['university']} - {p.get('country', '')}) [Tier {p.get('tier', '1')}]")
            if args.scheduled:
                print(f"Scheduled: {format_professor_schedule_time(p, schedule[str(p['id'])])} recipient local")
            print(f"Recipient: {p['email']}")
            print(f"Subject: {subj}")
            print(f"--------------------------------------------------")
            print(bdy)
            print(f"==================================================\n")
        return

    if not sender_email or not sender_password:
        print("❌ SENDER_EMAIL and SENDER_PASSWORD required.")
        sys.exit(1)

    server = None
    sent_count = 0
    failed_count = 0

    send_batch = sorted(batch, key=lambda item: schedule[str(item["id"])] if args.scheduled else str(item["id"]))
    for i, p in enumerate(send_batch, 1):
        if args.scheduled:
            target_time = schedule[str(p["id"])]
            print(f"\n🗓️ {p['name']} scheduled for {format_professor_schedule_time(p, target_time)} recipient local")
            wait_until_utc(target_time)

        v_idx = variant_index(p)
        subj, bdy = format_email_content(p, variant_idx=v_idx, language=forced_language)
        recip_email = p["email"].strip()

        # Connection-quality gate (cannot be bypassed by --allow-unreviewed):
        # generic fallback wording never dispatches automatically.
        quality_block = get_dispatch_block_reason(p, daily_limit=args.daily_limit, body=bdy)
        if quality_block and "defensible" in quality_block:
            print(f"🛑 [{i}] BLOCKED — {quality_block}: {p['name']} <{recip_email}>")
            failed_count += 1
            continue

        if args.interactive:
            print(f"\n[{i}/{len(batch)}] Reviewing email for {p['name']} ({p['university']}):")
            print(f"Subject: {subj}\nBody snippet:\n{bdy[:300]}...\n")
            choice = input("Press [Enter] to send, [e] to edit, or [s] to skip: ").strip().lower()
            if choice == "s":
                print(f"⏭️ Skipped {p['name']}.")
                continue
            elif choice == "e":
                print("Enter your custom connection sentence to inject (or Enter to keep auto):")
                custom_text = input("> ").strip()
                if custom_text:
                    bdy = format_email_content(p, variant_idx=v_idx, language=forced_language)[1].replace(build_smart_connection(p, is_french=(forced_language == "fr" if forced_language else False)), custom_text)

        # Ensure active, authenticated SMTP connection before every send
        try:
            server = ensure_smtp_connection(server, sender_email, sender_password)
        except Exception as e:
            print(f"❌ SMTP Connection Failed: {e}")
            failed_count += 1
            continue

        print(f"[{i}/{len(batch)}] Sending to {p['name']} <{recip_email}> ({p['university']})...", end=" ")
        try:
            send_single_email(server, sender_email, recip_email, subj, bdy, args.cv, toefl_attachment)
            p["variant"] = v_idx
            record_sent_email(p, sender_email)
            print("✓ SENT & CRM UPDATED")
            sent_count += 1
        except Exception as e:
            print(f"✗ FAILED ({e})")
            failed_count += 1
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    pass
                server = None

        if i < len(send_batch) and not args.scheduled:
            delay = random.randint(args.delay_min, args.delay_max)
            print(f"⏳ Sleeping {delay}s (anti-spam human pacing)...")
            time.sleep(delay)

    if server is not None:
        try:
            server.quit()
        except Exception:
            pass

    print(f"\n🎉 Dispatch Complete! Sent: {sent_count}, Failed: {failed_count}")
    print_stats()

if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)
    except KeyboardInterrupt:
        print("\n\n🛑 Process interrupted by user. Exiting cleanly.")
        sys.exit(130)
