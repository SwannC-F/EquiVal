"""
analyze_pappers.py
==================
Analyse financière multi-années à partir des fichiers JSON Pappers.
Objectif : calculer un scoring financier global basé sur 5 axes principaux :
    1. Croissance
    2. Rentabilité
    3. Structure financière
    4. Liquidité et BFR
    5. Efficience opérationnelle
"""

import json
import os
import statistics
from pathlib import Path


# === 1. CONFIGURATION ===

RAW_PATH = Path(__file__).parent / "../raw/pappers_test"
INPUT_FILE = RAW_PATH / "317480135_pappers.json"  # adapte au besoin

# Pondération du score global (somme = 1.0)
WEIGHTS = {
    "growth": 0.2,
    "profitability": 0.25,
    "structure": 0.25,
    "liquidity": 0.15,
    "efficiency": 0.15,
}


# === 2. FONCTIONS D'AIDE ===

def safe_ratio(value, lower, upper):
    """Renvoie un score entre 0 et 1 selon la position du ratio dans [lower, upper]."""
    if value is None:
        return 0
    if value <= lower:
        return 0
    if value >= upper:
        return 1
    return (value - lower) / (upper - lower)


def average(values):
    """Moyenne sécurisée."""
    vals = [v for v in values if v is not None]
    return statistics.mean(vals) if vals else 0


# === 3. ANALYSE PRINCIPALE ===

def analyze_finances(finances: list) -> dict:
    """Analyse un bloc 'finances' ou 'finances_consolidees'."""
    if not finances:
        return {}

    # Tri des années
    finances = sorted(finances, key=lambda x: x.get("annee", 0))

    # Extraction des séries
    ca = [f.get("chiffre_affaires") for f in finances]
    growth = [f.get("taux_croissance_chiffre_affaires") for f in finances]
    ebitda_marge = [f.get("taux_marge_EBITDA") for f in finances]
    roe = [f.get("rentabilite_fonds_propres") for f in finances]
    autonomy = [f.get("autonomie_financiere") for f in finances]
    debt_ratio = [f.get("ratio_endettement") for f in finances]
    liquidity = [f.get("liquidite_generale") for f in finances]
    caf_ca = [f.get("capacite_autofinancement_CA") for f in finances]
    bfr_days = [f.get("BFR_jours_CA") for f in finances]

    # 1. Croissance
    score_growth = safe_ratio(average(growth), 0, 15)

    # 2. Rentabilité
    score_profitability = (
        0.4 * safe_ratio(average(ebitda_marge), 0, 20)
        + 0.3 * safe_ratio(average(roe), 0, 20)
        + 0.3 * safe_ratio(average(f.get("marge_nette", 0) for f in finances), 0, 15)
    )

    # 3. Structure financière
    score_structure = (
        0.6 * safe_ratio(average(autonomy), 20, 60)
        + 0.4 * (1 - abs(safe_ratio(average(debt_ratio), -1, 1) - 0.5) * 2)
    )

    # 4. Liquidité et BFR
    score_liquidity = (
        0.5 * safe_ratio(average(liquidity), 1, 2.5)
        + 0.5 * (1 - safe_ratio(abs(average(bfr_days)), 30, 90))
    )

    # 5. Efficience
    score_efficiency = (
        0.6 * safe_ratio(average(caf_ca), 5, 20)
        + 0.4 * (1 - safe_ratio(abs(average(bfr_days)), 30, 100))
    )

    # === Score global ===
    global_score = (
        WEIGHTS["growth"] * score_growth
        + WEIGHTS["profitability"] * score_profitability
        + WEIGHTS["structure"] * score_structure
        + WEIGHTS["liquidity"] * score_liquidity
        + WEIGHTS["efficiency"] * score_efficiency
    ) * 100

    return {
        "growth": round(score_growth * 100, 1),
        "profitability": round(score_profitability * 100, 1),
        "structure": round(score_structure * 100, 1),
        "liquidity": round(score_liquidity * 100, 1),
        "efficiency": round(score_efficiency * 100, 1),
        "global_score": round(global_score, 1),
    }


# === 4. MAIN ===

def main():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(f"Fichier non trouvé : {INPUT_FILE}")

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    finances = data.get("finances", [])
    finances_consolidees = data.get("finances_consolidees", [])

    print("=== ANALYSE PAPPERS ===\n")
    if finances_consolidees:
        print("→ Données consolidées :")
        scores = analyze_finances(finances_consolidees)
    else:
        print("→ Données sociales :")
        scores = analyze_finances(finances)

    for k, v in scores.items():
        print(f"{k.capitalize():<15} : {v:.1f}/100")

    print("\n✅ Score global :", scores["global_score"], "/100")


if __name__ == "__main__":
    main()
