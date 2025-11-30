# src/sourcing/scripts/enrich_pappers.py
import os
import time
import json
import requests
import pandas as pd
from pathlib import Path
from typing import Optional

# ------ CONFIG ------
BASE_DIR = Path(__file__).resolve().parents[3]
DELTA_DATE = "2025-11-08"   # dossier delta à traiter
DELTA_DIR = BASE_DIR / "src" / "sourcing" / "processed" / "deltas" / DELTA_DATE
INPUT_FILE = DELTA_DIR / "new_entities.csv"
OUTPUT_FILE = DELTA_DIR / "new_entities_enriched.csv"
CACHE_FILE = BASE_DIR / "src" / "sourcing" / "config" / ".cache_pappers.json"

# Read token from environment first, fallback to secrets.env if exists
API_TOKEN = os.environ.get("PAPPERS_API_TOKEN")
if not API_TOKEN:
    env_path = BASE_DIR / "src" / "sourcing" / "config" / "secrets.env"
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("PAPPERS_API_TOKEN="):
                    API_TOKEN = line.strip().split("=", 1)[1]
                    break

if not API_TOKEN:
    raise SystemExit("[ERR] PAPPERS_API_TOKEN not found. Export env var or add to secrets.env")

HEADERS = {"Accept": "application/json"}
BASE_URL = "https://api.pappers.fr/v2/entreprise"

# Rate control: tune to your plan. 0.5s is conservative for low volume.
SLEEP_BETWEEN = 0.5
MAX_RETRIES = 5
BACKOFF_FACTOR = 1.5

# --------------------

def load_cache():
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def save_cache(cache):
    CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")

def fetch_pappers(siren: str, cache: dict) -> Optional[dict]:
    if siren in cache:
        return cache[siren]

    params = {"siren": siren, "api_token": API_TOKEN}
    attempt = 0
    wait = SLEEP_BETWEEN
    while attempt < MAX_RETRIES:
        try:
            r = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=30)
            if r.status_code == 200:
                data = r.json()
                cache[siren] = data
                save_cache(cache)
                time.sleep(SLEEP_BETWEEN)
                return data
            elif r.status_code in (429, 503):
                # rate limit / service busy -> backoff
                print(f"[WARN] {siren} -> {r.status_code}, backing off {wait:.1f}s")
                time.sleep(wait)
                wait *= BACKOFF_FACTOR
                attempt += 1
            else:
                # other HTTP errors: log and return None
                print(f"[WARN] {siren} -> HTTP {r.status_code}")
                return None
        except requests.RequestException as e:
            print(f"[ERR] network {siren}: {e}, retrying in {wait:.1f}s")
            time.sleep(wait)
            wait *= BACKOFF_FACTOR
            attempt += 1
    print(f"[ERR] Max retries reached for {siren}")
    return None

def main(limit: Optional[int] = None):
    if not INPUT_FILE.exists():
        raise SystemExit(f"[ERR] Input file not found: {INPUT_FILE}")

    df = pd.read_csv(INPUT_FILE, dtype=str)
    if "siren" not in df.columns:
        raise SystemExit("[ERR] Input CSV must include a 'siren' column")

    sirens = df["siren"].dropna().unique().tolist()
    if limit:
        sirens = sirens[:limit]

    cache = load_cache()
    results = []

    for i, siren in enumerate(sirens, 1):
        print(f"[INFO] ({i}/{len(sirens)}) Fetching {siren}")
        data = fetch_pappers(siren, cache)
        if not data:
            results.append({"siren": siren, "pappers_ok": False})
            continue

        # Extract relevant fields safely
        comptes = data.get("comptes") or []
        last_compte = comptes[0] if comptes else {}
        ca = last_compte.get("chiffre_affaires")
        resultat = last_compte.get("resultat")
        date_cloture = last_compte.get("date_cloture")

        results.append({
            "siren": siren,
            "denomination": data.get("denomination"),
            "date_creation": data.get("date_creation"),
            "ca": ca,
            "resultat": resultat,
            "date_cloture": date_cloture,
            "pappers_ok": True
        })

    out_df = pd.DataFrame(results)
    out_df.to_csv(OUTPUT_FILE, index=False)
    print(f"[OK] Enrichissement terminé → {OUTPUT_FILE}")
    print(f"[OK] Cache saved → {CACHE_FILE}")

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=None, help="Limit number of siren to enrich (for tests)")
    args = p.parse_args()
    main(limit=args.limit)
