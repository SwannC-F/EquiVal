import requests, os, datetime, yaml

# Détermine automatiquement la racine du projet
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))

# Charge la config
CONFIG_PATH = os.path.join(BASE_DIR, "src", "sourcing", "config", "settings.yaml")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    config = yaml.safe_load(f)

# Récupère les infos
url = config["sources"]["sirene"]["url"]
raw_dir = os.path.join(BASE_DIR, config["storage"]["raw_dir"])
today = datetime.date.today().isoformat()

# Crée le dossier complet : EquiVal/src/sourcing/raw/sirene/2025-11-07/
dest_dir = os.path.join(raw_dir, "sirene", today)
os.makedirs(dest_dir, exist_ok=True)
# Téléchargement en streaming
response = requests.get(url, stream=True)
response.raise_for_status()  # Stoppe si erreur réseau

dest_path = os.path.join(dest_dir, "sirene_stock.csv.gz")

# Écriture propre, compatible gros fichiers
with open(dest_path, "wb") as f:
    for chunk in response.iter_content(chunk_size=8192):
        if chunk:
            f.write(chunk)

print(f"[OK] Sirene dump stored → {dest_path}")
