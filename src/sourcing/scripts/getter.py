import os
import requests
from xml.etree import ElementTree
from pathlib import Path

# --- Configuration des chemins ---
# On remonte de 3 niveaux par rapport à l'emplacement de ce script
BASE_DIR = Path(__file__).resolve().parents[3]
# Le dossier de destination (Input pour le pipeline, Output pour ce script)
INPUT_DIR = BASE_DIR / "src" / "sourcing" / "raw" / "sirene"

BASE_URL = "https://object.files.data.gouv.fr/data-pipeline-open"
PREFIX = "siren/stock/"

# Création du dossier s'il n'existe pas (parents=True crée les dossiers intermédiaires)
print(f"Dossier de destination : {INPUT_DIR}")
INPUT_DIR.mkdir(parents=True, exist_ok=True)

# --- Logique de récupération ---

# URL de l'API S3 pour lister les fichiers
list_url = f"{BASE_URL}?prefix={PREFIX}"

print(f"Listing des fichiers depuis {list_url}...")
response = requests.get(list_url)
response.raise_for_status()

# Parser le XML
root = ElementTree.fromstring(response.content)

files = []
# Namespace S3
ns = {'s3': 'http://s3.amazonaws.com/doc/2006-03-01/'}

for contents in root.findall('.//s3:Contents', ns):
    key_elem = contents.find('s3:Key', ns)
    if key_elem is not None:
        key = key_elem.text
        # Ignorer les "dossiers" (clés qui se terminent par /)
        if not key.endswith('/'):
            filename = key.split("/")[-1]
            # Filtrer uniquement les fichiers de 2023 à 2025 ou Stock
            if filename.startswith(('2023-', '2024-', '2025-', 'Stock')):
                files.append(key)

print(f"\n{len(files)} fichiers trouvés.\n")

# Afficher la liste des fichiers disponibles
for i, key in enumerate(files, 1):
    filename = key.split("/")[-1]
    print(f"{i}. {filename}")

print(f"\n\nTotal: {len(files)} fichiers")

# --- Téléchargement ---
for key in files:
    dl_url = f"{BASE_URL}/{key}"
    # Extraction du nom du fichier
    filename_str = key.split("/")[-1]
    # Construction du chemin complet avec pathlib
    file_path = INPUT_DIR / filename_str

    print(f"Téléchargement vers : {file_path}")

    with requests.get(dl_url, stream=True) as r:
        r.raise_for_status()
        with open(file_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)

print("Téléchargement terminé.")