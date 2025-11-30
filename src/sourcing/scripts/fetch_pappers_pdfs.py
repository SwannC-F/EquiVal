import os
import json
import requests
from pathlib import Path

# ============================================================
# CONFIG DE BASE
# ============================================================

TOKEN = os.environ.get("PAPPERS_API_TOKEN") or "REDACTED"

if TOKEN == "TA_CLE_PAPPERS_ICI":
    raise SystemExit("[ERR] Configure d'abord ton token Pappers (var env ou dans le code).")

BASE_URL = "https://api.pappers.fr/v2/document"

BASE_DIR = Path(__file__).resolve().parents[3]
INPUT_DIR = BASE_DIR / "src" / "sourcing" / "raw" / "pappers_test"
OUTPUT_DIR = BASE_DIR / "src" / "sourcing" / "raw" / "pdfs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ============================================================
# FONCTIONS
# ============================================================

def download_pdf(token: str, filename: str, dest_dir: Path, section: str = ""):
    """Télécharge un PDF Pappers à partir d’un token, en gérant les formats RNCS."""
    base_url = "https://api.pappers.fr/v2/document"
    alt_url = "https://api.pappers.fr/v2/telechargement"

    params = {"api_token": TOKEN, "token": token}

    # ajout du paramètre obligatoire pour RNCS
    if section == "comptes":
        params["type_document"] = "comptes"
    elif section == "depots_actes":
        params["type_document"] = "actes"
    elif section == "publications_bodacc":
        params["type_document"] = "bodacc"

    try:
        r = requests.get(alt_url, params=params, timeout=20)
        if r.status_code == 400:
            # fallback vers /document pour les autres formats
            r = requests.get(base_url, params=params, timeout=20)

        r.raise_for_status()
        filepath = dest_dir / filename
        with open(filepath, "wb") as f:
            f.write(r.content)
        print(f"✅ Téléchargé : {filename} ({section or 'standard'})")
        return True
    except Exception as e:
        print(f"❌ Erreur pour {filename}: {e}")
        return False

def process_json_file(json_path: Path):
    """Parcourt un fichier JSON Pappers et télécharge les PDF (comptes, actes, bodacc)."""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    siren = data.get("siren", "unknown")
    dest_dir = OUTPUT_DIR / siren
    dest_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n=== Traitement du SIREN {siren} ({json_path.name}) ===")

    sections = {
        "comptes": "comptes annuels",
        "depots_actes": "actes déposés",
        "publications_bodacc": "publications BODACC",
    }

    for section, desc in sections.items():
        items = data.get(section, [])
        if not items:
            continue

        print(f"📂 {desc} trouvés : {len(items)}")
        for i, item in enumerate(items, start=1):
            token = item.get("token")
            if not token:
                continue
            filename = (
                item.get("nom_fichier_pdf")
                or f"{section}_{i}_{siren}.pdf"
            )
            download_pdf(token, filename, dest_dir)


def main():
    """Boucle sur tous les fichiers JSON dans /pappers_test."""
    json_files = list(INPUT_DIR.glob("*.json"))
    if not json_files:
        print("Aucun fichier JSON trouvé dans /pappers_test/.")
        return

    print(f"🧾 {len(json_files)} fichier(s) JSON détecté(s).")
    for json_path in json_files:
        process_json_file(json_path)

    print("\n✨ Téléchargement terminé.")


if __name__ == "__main__":
    main()
