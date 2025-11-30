import os
import subprocess
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = BASE_DIR / "src" / "sourcing" / "scripts"


PIPELINE = [
    ("fetch_sirene.py", "Téléchargement du dump Sirene brut"),
    ("normalize_sirene_full.py", "Normalisation complète du dump Sirene"),
    ("compute_deltas.py", "Calcul des deltas entre deux dumps"),
    ("enrich_pappers.py", "Enrichissement des nouvelles entités via Pappers API"),
]

def run_script(script_name: str, description: str):
    """Exécute un script Python et logge son état."""
    script_path = SCRIPTS_DIR / script_name
    if not script_path.exists():
        print(f"[SKIP] {script_name} introuvable.")
        return

    print(f"\n=== {description} ===")
    print(f"→ Script : {script_path}")
    start = time.time()
    try:
        result = subprocess.run(
            ["python", str(script_path)],
            check=True,
            capture_output=True,
            text=True
        )
        duration = time.time() - start
        print(result.stdout)
        print(f"[OK] {script_name} exécuté en {duration:.2f}s\n")
    except subprocess.CalledProcessError as e:
        print(f"[ERR] {script_name} a échoué : {e}\n{e.stderr}")

def main():
    print("==============================================")
    print("   PIPELINE DE SOURCING — EQUIVAL (Sirene + Pappers)")
    print("==============================================\n")

    for script, desc in PIPELINE:
        run_script(script, desc)

    print("=== Pipeline terminé ===")
    print("Vérifie les dossiers : processed/, deltas/, et les logs Pappers pour validation.")

if __name__ == "__main__":
    main()
