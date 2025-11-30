import os
import json
from pathlib import Path

# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parents[3]
INPUT_DIR = BASE_DIR / "src" / "sourcing" / "raw" / "pappers_test"

json_files = list(INPUT_DIR.glob("*.json"))
if not json_files:
    raise SystemExit("[ERR] Aucun fichier JSON trouvé dans pappers_test/")

JSON_PATH = json_files[0]
print(f"Lecture de {JSON_PATH.name}")

with open(JSON_PATH, "r", encoding="utf-8") as f:
    data = json.load(f)


# ============================================================
# OUTILS
# ============================================================

def safe_get(obj, *keys, default=None):
    """Accès sécurisé à des clés imbriquées."""
    for k in keys:
        if isinstance(obj, dict) and k in obj:
            obj = obj[k]
        else:
            return default
    return obj


# ============================================================
# EXTRACTION
# ============================================================

info = {
    "siren": data.get("siren"),
    "denomination": data.get("denomination"),
    "forme_juridique": data.get("forme_juridique"),
    "categorie_juridique": data.get("categorie_juridique"),
    "date_creation": data.get("date_creation"),
    "date_debut_activite": data.get("date_debut_activite"),
    "statut_rcs": data.get("statut_rcs"),
    "greffe": data.get("greffe"),
    "numero_rcs": data.get("numero_rcs"),
    "code_naf": data.get("code_naf"),
    "libelle_code_naf": data.get("libelle_code_naf"),
    "domaine_activite": data.get("domaine_activite"),
    "objet_social": data.get("objet_social"),
    "capital": data.get("capital"),
    "effectif_min": data.get("effectif_min"),
    "effectif_max": data.get("effectif_max"),
    "annee_effectif": data.get("annee_effectif"),
    "adresse_siege": safe_get(data, "siege", "adresse_ligne_1"),
    "code_postal": safe_get(data, "siege", "code_postal"),
    "ville": safe_get(data, "siege", "ville"),
    "pays": safe_get(data, "siege", "pays"),
    "dirigeants": [
        {
            "nom": d.get("nom_complet"),
            "qualite": d.get("qualite"),
            "date_prise_de_poste": d.get("date_prise_de_poste"),
        }
        for d in data.get("representants", [])
    ],
    "comptes": [
        {
            "annee": c.get("annee"),
            "chiffre_affaires": c.get("chiffre_affaires"),
            "resultat": c.get("resultat"),
            "effectif": c.get("effectif"),
            "marge_nette": c.get("marge_nette"),
            "rentabilite_fonds_propres": c.get("rentabilite_fonds_propres"),
            "fonds_propres": c.get("fonds_propres"),
            "date_cloture": c.get("date_cloture_exercice"),
        }
        for c in data.get("finances", [])
    ],
    "publications_bodacc": len(data.get("publications_bodacc", [])),
    "nb_actes": len(data.get("depots_actes", [])),
}


# ============================================================
# AFFICHAGE
# ============================================================

print("\n--- ENTREPRISE ---")
for k, v in info.items():
    if k not in ["dirigeants", "comptes"]:
        print(f"{k:25s}: {v}")

print("\n--- DIRIGEANTS ---")
if info["dirigeants"]:
    for d in info["dirigeants"]:
        print(f"{d['nom']} - {d['qualite']} (depuis {d['date_prise_de_poste']})")
else:
    print("Aucun dirigeant identifié")

print("\n--- COMPTES ANNUELS ---")
if info["comptes"]:
    for c in info["comptes"]:
        print(
            f"{c['annee']}: CA={c['chiffre_affaires']}, "
            f"Résultat={c['resultat']}, Marge nette={c['marge_nette']}, "
            f"Fonds propres={c['fonds_propres']}"
        )
else:
    print("Aucun compte trouvé")

print("\n--- PUBLICATIONS ---")
print(f"Publications BODACC: {info['publications_bodacc']}")
print(f"Actes déposés: {info['nb_actes']}")
