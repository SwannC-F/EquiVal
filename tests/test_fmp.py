import os
import pandas as pd
from fmp_python.fmp import FMP
# <-- provient du package fmp_python
def test_uno():
    fmp = FMP(api_key=os.getenv("FMP_API_KEY"))
    print(dir(fmp))
def test_fmp_income_statement():
    """
    Test de connexion FMP (package fmp_python).
    Vérifie que l'income statement d'AAPL est bien récupéré et non vide.
    """
    api_key = os.getenv("FMP_API_KEY")
    assert api_key, "La variable d'environnement FMP_API_KEY est absente."

    fmp = FMP(api_key=api_key)

    # Récupération des états financiers
    income_data = fmp.income_statement("AAPL", period="annual", limit=5)
    assert income_data, "Aucune donnée income_statement récupérée via FMP."

    # Conversion en DataFrame
    df = pd.DataFrame(income_data)
    print("\nColonnes income_statement :", df.columns.tolist())
    print(df.head())

    assert not df.empty, "Le DataFrame income_statement est vide."
    # Optionnel : vérifier présence de quelques colonnes clés
    assert "symbol" in df.columns or "revenue" in df.columns, \
        "Colonnes essentielles manquantes dans income_statement"
