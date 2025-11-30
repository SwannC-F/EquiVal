import os
import zipfile
import pandas as pd
import datetime

# === CONFIG GÉNÉRALE ===
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
RAW_DIR = os.path.join(BASE_DIR, "src", "sourcing", "raw", "sirene")
PROCESSED_DIR = os.path.join(BASE_DIR, "src", "sourcing", "processed", "normalized")

# Version du jour
today = "2025-11-01"
src_path = os.path.join(RAW_DIR, today, "sirene_stock.zip")
dest_dir = os.path.join(PROCESSED_DIR, today)
os.makedirs(dest_dir, exist_ok=True)
dest_file = os.path.join(dest_dir, "sirene_full.csv")

print(f"[INFO] Lecture de l’archive : {src_path}")

# === LECTURE DE L’ARCHIVE ===
with zipfile.ZipFile(src_path, "r") as zip_ref:
    csv_files = [f for f in zip_ref.namelist() if f.endswith(".csv")]
    if not csv_files:
        raise FileNotFoundError("Aucun fichier CSV trouvé dans l’archive.")
    csv_name = csv_files[0]
    print(f"[INFO] Fichier CSV trouvé : {csv_name}")

    # === TRAITEMENT PAR CHUNKS ===
    reader = pd.read_csv(
        zip_ref.open(csv_name),
        sep=",",
        dtype=str,
        chunksize=250000,  # Ajuste selon la RAM dispo
        low_memory=False
    )

    # Écriture incrémentale
    first_chunk = True
    for i, chunk in enumerate(reader):
        mode = "w" if first_chunk else "a"
        header = first_chunk
        chunk.to_csv(dest_file, index=False, mode=mode, header=header)
        first_chunk = False
        if i % 5 == 0:
            print(f"[INFO] {i * 250000:,} lignes traitées...")

print(f"[OK] Fichier complet créé → {dest_file}")
print(f"[OK] Date : {today}")
