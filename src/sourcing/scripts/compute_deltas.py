import pandas as pd
import os
import datetime

# Détection automatique du dossier projet
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
PROCESSED_DIR = os.path.join(BASE_DIR, "src", "sourcing", "processed", "normalized")

# --- PARAMÈTRES À MODIFIER ---
previous_date = "2025-10-01"   # dossier du dump "ancien"
current_date = "2025-11-01"    # dossier du dump "récent"
# -----------------------------

old_path = os.path.join(PROCESSED_DIR, previous_date, "sirene_light.csv")
new_path = os.path.join(PROCESSED_DIR, current_date, "sirene_light.csv")

print(f"[INFO] Chargement des fichiers :\n→ Ancien : {old_path}\n→ Nouveau : {new_path}")

# Lecture rapide (on garde les colonnes utiles)
cols = ["siren", "etatAdministratifEtablissement", "dateCreationEtablissement"]
old = pd.read_csv(old_path, dtype=str, usecols=cols)
new = pd.read_csv(new_path, dtype=str, usecols=cols)

# On garde un seul état par siren (le plus récent)
old_state = old.groupby("siren").last().reset_index()
new_state = new.groupby("siren").last().reset_index()

# --- Comparaison ---
newly_created = new_state[~new_state["siren"].isin(old_state["siren"])]
closed = old_state[~old_state["siren"].isin(new_state["siren"])]

# Détection des changements d'état (A <-> F)
merged = pd.merge(old_state, new_state, on="siren", suffixes=("_old", "_new"))
state_changes = merged[
    merged["etatAdministratifEtablissement_old"] != merged["etatAdministratifEtablissement_new"]
]

# --- Sauvegarde ---
DELTA_DIR = os.path.join(BASE_DIR, "src", "sourcing", "processed", "deltas", current_date)
os.makedirs(DELTA_DIR, exist_ok=True)

newly_created.to_csv(os.path.join(DELTA_DIR, "new_entities.csv"), index=False)
closed.to_csv(os.path.join(DELTA_DIR, "closed_entities.csv"), index=False)
state_changes.to_csv(os.path.join(DELTA_DIR, "state_changes.csv"), index=False)

# --- Résumé ---
print(f"\n[OK] Δ détecté → {DELTA_DIR}")
print(f"→ {len(newly_created)} nouvelles entreprises")
print(f"→ {len(closed)} fermetures")
print(f"→ {len(state_changes)} changements d’état")
