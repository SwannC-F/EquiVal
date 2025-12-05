import os
import requests
import yaml
import datetime

# === 1. Racine du projet ===
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))

# === 2. Config YAML ===
CONFIG_PATH = os.path.join(BASE_DIR, "src", "sourcing", "config", "settings.yaml")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    config = yaml.safe_load(f)

# === 3. Base URL et stockage ===
BASE_URL = "https://object.infra.data.gouv.fr/data-pipeline-open/siren/stock/"
RAW_DIR = os.path.join(BASE_DIR, config["storage"]["raw_dir"])

# === 4. Génération des 12 derniers dumps mensuels ===
TYPES = ["StockUniteLegale_utf8.zip", "StockEtablissement_utf8.zip"]
today = datetime.date.today()
dates = [(today.replace(day=1) - datetime.timedelta(days=30 * i)).strftime("%Y-%m-01") for i in range(12)]

print(f"[INFO] Tentative de téléchargement des dumps SIRENE pour les 12 derniers mois...")

for dump_date in dates:
    for filetype in TYPES:
        filename = f"{dump_date}-{filetype}"
        file_url = BASE_URL + filename

        dest_dir = os.path.join(RAW_DIR, "sirene", dump_date)
        os.makedirs(dest_dir, exist_ok=True)
        dest_path = os.path.join(dest_dir, filetype)

        # Vérifie si le fichier existe déjà
        if os.path.exists(dest_path):
            print(f"✅ Déjà présent : {filename}")
            continue

        # Vérifie si l’URL existe
        head = requests.head(file_url)
        if head.status_code != 200:
            print(f"❌ Introuvable : {filename}")
            continue

        print(f"⬇️ Téléchargement : {filename}")
        with requests.get(file_url, stream=True) as r:
            r.raise_for_status()
            with open(dest_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

        print(f"✅ Terminé : {filename}")

print("\n[OK] Synchronisation terminée.")

