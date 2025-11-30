
"""
extract_pappers_metadata.py — v2
Compatible avec JSON Pappers plat ou encapsulé.
"""

import json
from pathlib import Path
from datetime import datetime

RAW_PATH = Path(__file__).parent / "../raw/pappers_test"
INPUT_FILE = RAW_PATH / "317480135_pappers.json"


def extract_metadata(data: dict) -> dict:
    """Extraction robuste des métadonnées clés Pappers (quelle que soit la structure)."""

    # Si les infos sont directement à la racine
    ent = data.get("entreprise") or data

    meta = {
        "siren": ent.get("siren") or ent.get("siren_formate"),
        "nom_entreprise": ent.get("nom_entreprise") or ent.get("denomination") or ent.get("nom_complet"),
        "forme_juridique": ent.get("forme_juridique"),
        "categorie_entreprise": ent.get("categorie_entreprise"),
        "tranche_effectif": ent.get("tranche_effectif_salariee") or ent.get("tranche_effectif"),
        "date_creation": ent.get("date_creation"),
        "etat_entreprise": ent.get("etat_entreprise") or ent.get("etat"),
        "dernier_traitement": ent.get("date_dernier_traitement"),
    }

    # Ancienneté
    try:
        if meta["date_creation"]:
            meta["anciennete"] = datetime.now().year - int(meta["date_creation"][:4])
        else:
            meta["anciennete"] = None
    except Exception:
        meta["anciennete"] = None

    # Bénéficiaires effectifs
    be = data.get("beneficiaires_effectifs", [])
    meta["nb_beneficiaires"] = len(be)
    if be:
        parts = [b.get("pourcentage_parts") for b in be if b.get("pourcentage_parts")]
        meta["max_part"] = max(parts) if parts else None
        meta["capital_concentre"] = meta["max_part"] and meta["max_part"] >= 50
    else:
        meta["max_part"] = None
        meta["capital_concentre"] = None

    # Dirigeants
    dirigeants = data.get("dirigeants") or ent.get("dirigeants") or []
    meta["nb_dirigeants"] = len(dirigeants)
    meta["dirigeants_principaux"] = [d.get("nom") or d.get("nom_complet") for d in dirigeants[:3] if d]

    # Documents
    docs = data.get("documents", [])
    meta["nb_documents"] = len(docs)
    meta["dernier_depot"] = None
    if docs:
        dates = [d.get("date_depot") for d in docs if d.get("date_depot")]
        if dates:
            try:
                meta["dernier_depot"] = max(dates)
            except Exception:
                pass

    # Activité
    meta["code_naf"] = ent.get("code_naf") or ent.get("code_activite_principale")
    meta["libelle_naf"] = ent.get("libelle_naf") or ent.get("libelle_activite_principale")
    meta["objet_social"] = ent.get("objet_social")

    # Établissements
    etabs = data.get("etablissements") or ent.get("etablissements") or []
    meta["nb_etablissements"] = len(etabs)
    if etabs:
        etab = etabs[0]
        meta["departement_principal"] = etab.get("code_departement")
        meta["ville_principale"] = etab.get("ville")

    # Publications BODACC
    bodaccs = data.get("publications_bodacc") or []
    meta["nb_publications_bodacc"] = len(bodaccs)
    if bodaccs:
        meta["types_publications_bodacc"] = list({b.get("type_publication") for b in bodaccs if b.get("type_publication")})
    else:
        meta["types_publications_bodacc"] = []

    # Tags analytiques
    meta["profil_type"] = "Mature" if (meta["anciennete"] and meta["anciennete"] > 10) else "Jeune"
    meta["structure_simple"] = meta["nb_dirigeants"] <= 2 and meta["nb_beneficiaires"] <= 2

    return meta


def main():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(f"Fichier introuvable : {INPUT_FILE}")

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    meta = extract_metadata(data)

    print("=== EXTRACTION MÉTADONNÉES PAPPERS (v2) ===\n")
    for k, v in meta.items():
        print(f"{k:<30}: {v}")


if __name__ == "__main__":
    main()
