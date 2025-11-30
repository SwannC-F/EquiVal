import os
import json
import requests
from pathlib import Path

# --- CONFIG DE BASE ---
SIREN = "317480135"  # exemple : INFOTEL
TOKEN = os.environ.get("PAPPERS_API_TOKEN") or "REDACTED"

if TOKEN == "TA_CLE_PAPPERS_ICI":
    raise SystemExit("[ERR] Configure d'abord ton token Pappers (var env ou dans le code).")

BASE_URL = "https://api.pappers.fr/v2/entreprise"
SAVE_DIR = Path(__file__).resolve().parents[3] / "src" / "sourcing" / "raw" / "pappers_test"
SAVE_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = SAVE_DIR / f"{SIREN}_pappers.json"

# --- REQUÊTE ---
params = {"siren": SIREN, "api_token": TOKEN}
print(f"[INFO] Envoi de la requête vers Pappers pour {SIREN} ...")
resp = requests.get(BASE_URL, params=params, timeout=30)

if resp.status_code != 200:
    raise SystemExit(f"[ERR] Requête échouée : {resp.status_code} - {resp.text}")

data = resp.json()

# --- SAUVEGARDE DU JSON BRUT ---
with open(OUT_PATH, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2, ensure_ascii=False)

print(f"[OK] Données enregistrées dans {OUT_PATH}")

# --- APERÇU DES CHAMPS IMPORTANTS ---
print("\n[APERÇU]")
print(f"Dénomination : {data.get('denomination')}")
print(f"Date création : {data.get('date_creation')}")
if data.get("comptes"):
    c = data['comptes'][0]
    print(f"Dernier CA : {c.get('chiffre_affaires')} €")
    print(f"Résultat : {c.get('resultat')} €")
    print(f"Date clôture : {c.get('date_cloture')}")
else:
    print("Aucun compte disponible.")
