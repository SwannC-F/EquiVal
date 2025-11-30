import zipfile, os, pandas as pd, datetime

# Définir la base du projet
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))

# Dossiers de travail
RAW_DIR = os.path.join(BASE_DIR, "src", "sourcing", "raw", "sirene")
PROCESSED_DIR = os.path.join(BASE_DIR, "src", "sourcing", "processed", "normalized")

# Date du jour (versioning)
today = datetime.date.today().isoformat()
src_path = os.path.join(RAW_DIR, today, "sirene_stock.zip")
dest_dir = os.path.join(PROCESSED_DIR, today)
os.makedirs(dest_dir, exist_ok=True)
dest_file = os.path.join(dest_dir, "sirene_light.csv")

print(f"[INFO] Lecture du fichier {src_path}")

# Extraction du nom du CSV à l'intérieur du ZIP
with zipfile.ZipFile(src_path, "r") as zip_ref:
    csv_name = [name for name in zip_ref.namelist() if name.endswith(".csv")][0]
    print(f"[INFO] Fichier trouvé dans l’archive : {csv_name}")

    # Lecture par chunks pour éviter de tout charger en RAM
    cols_to_keep = [
        "siren",
        "siret",
        "dateCreationEtablissement",
        "etatAdministratifEtablissement",
        "activitePrincipaleEtablissement",
        "trancheEffectifsEtablissement",
        "libelleCommuneEtablissement",
        "codePostalEtablissement",
        "enseigne1Etablissement"
    ]

    chunks = pd.read_csv(
        zip_ref.open(csv_name),
        sep=",",
        dtype=str,
        usecols=lambda c: c in cols_to_keep,
        chunksize=100000
    )

    # Fusionne les chunks et écrit le CSV allégé
    pd.concat(chunks).to_csv(dest_file, index=False)

print(f"[OK] Fichier normalisé créé → {dest_file}")
