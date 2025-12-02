# Architecture du Projet EquiVal

## 🎯 Vue d'ensemble

EquiVal est un projet ML avec 3 services principaux :
1. **Ingestion** : Téléchargement de données depuis diverses sources
2. **Process** : Transformation et préparation des données pour le ML
3. **Training** : Entraînement des modèles ML

## 📦 Stack Technique

### Outils et leur rôle

| Outil | Rôle | Où/Quand l'utiliser |
|-------|------|---------------------|
| **DVC** | Versioning des données (comme Git pour la data) | Track les fichiers dans `/data` après ingestion/process |
| **MinIO (S3)** | Stockage des données versionnées | Automatique via DVC, stocke les gros fichiers |
| **Airflow** | Orchestration des pipelines | Définir et exécuter les DAGs (ingestion → process → training) |
| **MLflow** | Tracking des expériences ML | Logger les métriques/paramètres pendant le training |
| **PostgreSQL** | Base de données | Métadonnées Airflow, historique MLflow |
| **Poetry** | Gestion des dépendances Python | Installer les packages du projet |

## 🏗️ Structure du Projet

```
EquiVal/
├── services/
│   ├── ingestion/          # Service 1 : Téléchargement données
│   │   ├── __init__.py
│   │   ├── downloaders/    # Scripts de téléchargement par source
│   │   │   ├── api_source1.py
│   │   │   ├── api_source2.py
│   │   │   └── scraper.py
│   │   └── config.yaml     # Config sources de données
│   │
│   ├── process/            # Service 2 : Transformation données
│   │   ├── __init__.py
│   │   ├── cleaning.py     # Nettoyage
│   │   ├── features.py     # Feature engineering
│   │   └── validation.py   # Validation qualité
│   │
│   └── training/           # Service 3 : Entraînement modèles
│       ├── __init__.py
│       ├── models/         # Définitions des modèles
│       ├── train.py        # Script d'entraînement
│       └── evaluate.py     # Évaluation des modèles
│
├── airflow/
│   └── dags/               # Pipelines Airflow
│       ├── ingestion_dag.py
│       ├── process_dag.py
│       └── training_dag.py
│
├── data/                   # Données (versionnées par DVC)
│   ├── raw/               # Données brutes (après ingestion)
│   ├── curated/           # Données nettoyées (après process)
│   ├── features/          # Features pour ML (après process)
│   └── models/            # Modèles entraînés (après training)
│
├── docs/                   # Documentation
├── infra/                  # Docker compose
└── scripts/               # Scripts utilitaires
```

## 🔄 Workflow Complet

### Phase 1 : Setup Initial (une seule fois)

```bash
# 1. Cloner et installer
git clone <repo>
cd EquiVal
poetry install

# 2. Démarrer l'infrastructure
make up

# 3. Exporter les variables pour DVC
source scripts/export_env.sh
```

### Phase 2 : Développement d'un Service

#### 🔹 Service INGESTION

**Objectif** : Télécharger les données brutes

```bash
# 1. Créer ton script de téléchargement
# services/ingestion/downloaders/ma_source.py

# 2. Exécuter l'ingestion
poetry run python services/ingestion/downloaders/ma_source.py

# 3. Les données sont dans data/raw/
ls data/raw/
# → dataset_2024-12-02.csv

# 4. Versionner avec DVC
source scripts/export_env.sh
make dvc-add FILE=data/raw/dataset_2024-12-02.csv

# 5. Committer le metadata
git add data/raw/dataset_2024-12-02.csv.dvc data/raw/.gitignore
git commit -m "feat(ingestion): Add dataset from source X"

# 6. Pousser les données vers S3
make dvc-push

# 7. Pousser le code
git push
```

#### 🔹 Service PROCESS

**Objectif** : Transformer les données brutes

```bash
# 1. Récupérer les données brutes (si besoin)
source scripts/export_env.sh
make dvc-pull

# 2. Créer/exécuter ton script de processing
poetry run python services/process/cleaning.py

# 3. Les données transformées sont dans data/curated/ et data/features/
ls data/curated/
# → cleaned_dataset.csv

# 4. Versionner avec DVC
make dvc-add FILE=data/curated/cleaned_dataset.csv
make dvc-add FILE=data/features/features.parquet

# 5. Committer + pousser
git add data/curated/*.dvc data/features/*.dvc
git commit -m "feat(process): Add cleaned dataset and features"
make dvc-push
git push
```

#### 🔹 Service TRAINING

**Objectif** : Entraîner les modèles

```bash
# 1. Récupérer les features
source scripts/export_env.sh
make dvc-pull

# 2. Créer/exécuter ton script d'entraînement
# (avec tracking MLflow intégré)
poetry run python services/training/train.py

# Dans train.py :
import mlflow

mlflow.set_experiment("my_experiment")
with mlflow.start_run():
    # ... ton code d'entraînement
    mlflow.log_param("learning_rate", 0.01)
    mlflow.log_metric("accuracy", 0.95)
    mlflow.sklearn.log_model(model, "model")

# 3. Le modèle est sauvegardé dans data/models/
ls data/models/
# → model_v1.pkl

# 4. Versionner avec DVC
make dvc-add FILE=data/models/model_v1.pkl

# 5. Committer + pousser
git add data/models/*.dvc
git commit -m "feat(training): Add model v1 with 95% accuracy"
make dvc-push
git push

# 6. Voir les résultats dans MLflow
# http://localhost:5001
```

### Phase 3 : Orchestration avec Airflow (optionnel mais recommandé)

Une fois tes scripts fonctionnels, automatise avec Airflow :

```python
# airflow/dags/ml_pipeline.py
from airflow import DAG
from airflow.operators.python import PythonOperator
from datetime import datetime

def ingest():
    # Appelle ton script d'ingestion
    from services.ingestion.downloaders.ma_source import download
    download()

def process():
    # Appelle ton script de processing
    from services.process.cleaning import clean
    clean()

def train():
    # Appelle ton script de training
    from services.training.train import train_model
    train_model()

with DAG('ml_pipeline', start_date=datetime(2024, 1, 1), schedule='@daily') as dag:
    ingestion_task = PythonOperator(task_id='ingest', python_callable=ingest)
    process_task = PythonOperator(task_id='process', python_callable=process)
    training_task = PythonOperator(task_id='train', python_callable=train)
    
    ingestion_task >> process_task >> training_task
```

Puis dans Airflow UI : http://localhost:8080

## 📊 Tracking et Suivi

### Suivre les données

```bash
# Voir quelles données sont trackées
make dvc-status

# Voir l'historique des versions
git log --oneline data/raw/*.dvc

# Récupérer une ancienne version
git checkout <commit-hash> data/raw/dataset.csv.dvc
make dvc-pull
```

### Suivre les expériences ML

1. **Pendant le training** : MLflow enregistre automatiquement
2. **Après le training** : Consulter http://localhost:5001
   - Comparer les runs
   - Voir les métriques/paramètres
   - Télécharger les modèles

### Suivre les pipelines

1. Airflow UI : http://localhost:8080
   - État des DAGs
   - Logs d'exécution
   - Historique des runs

## 🚀 Workflow Quotidien Recommandé

### Matin (début de journée)

```bash
# 1. Pull le code et les données
git pull
source scripts/export_env.sh
make dvc-pull

# 2. Démarrer l'infra si besoin
make up
```

### Développement

```bash
# 3. Travailler sur ton service
# → Modifier services/ingestion/... ou process/... ou training/...

# 4. Tester localement
poetry run python services/<service>/<script>.py

# 5. Si nouvelles données générées
make dvc-add FILE=data/<folder>/<file>
```

### Soir (fin de journée)

```bash
# 6. Committer le code ET les metadata DVC
git add services/ data/**/*.dvc
git commit -m "feat: description du travail"

# 7. Pousser données + code
make dvc-push
git push
```

## 🔍 Cas d'Usage Concrets

### Cas 1 : "Je veux télécharger de nouvelles données"

```bash
# Créer le script
vim services/ingestion/downloaders/nouvelle_source.py

# Exécuter
poetry run python services/ingestion/downloaders/nouvelle_source.py

# Versionner
source scripts/export_env.sh
make dvc-add FILE=data/raw/nouvelles_donnees.csv
git add data/raw/nouvelles_donnees.csv.dvc
git commit -m "feat(ingestion): Add data from nouvelle_source"
make dvc-push && git push
```

### Cas 2 : "Je veux transformer les données"

```bash
# Récupérer les données brutes
make dvc-pull

# Créer le script de transformation
vim services/process/mon_traitement.py

# Exécuter
poetry run python services/process/mon_traitement.py

# Versionner le résultat
make dvc-add FILE=data/curated/donnees_traitees.parquet
git add data/curated/donnees_traitees.parquet.dvc
git commit -m "feat(process): Transform data with mon_traitement"
make dvc-push && git push
```

### Cas 3 : "Je veux entraîner un modèle"

```bash
# Récupérer les features
make dvc-pull

# Créer le script d'entraînement
vim services/training/mon_modele.py

# Entraîner (avec MLflow)
poetry run python services/training/mon_modele.py

# Versionner le modèle
make dvc-add FILE=data/models/mon_modele.pkl
git add data/models/mon_modele.pkl.dvc
git commit -m "feat(training): Train mon_modele with accuracy=0.92"
make dvc-push && git push

# Consulter les métriques
# → http://localhost:5001
```

### Cas 4 : "Mon coéquipier a ajouté des données"

```bash
# Récupérer son code
git pull

# Récupérer ses données
source scripts/export_env.sh
make dvc-pull

# Continuer à travailler
```

### Cas 5 : "Je veux automatiser tout le pipeline"

```bash
# Créer le DAG Airflow
vim airflow/dags/mon_pipeline.py

# Airflow détecte automatiquement le nouveau DAG
# Aller sur http://localhost:8080
# Activer le DAG
# Déclencher manuellement ou attendre le schedule
```

## 🎓 Bonnes Pratiques

### ✅ À FAIRE

- ✅ Toujours `source scripts/export_env.sh` avant d'utiliser DVC
- ✅ Versionner TOUTES les données importantes avec DVC
- ✅ Utiliser MLflow pour tracker les expériences
- ✅ Créer des scripts réutilisables dans `services/`
- ✅ Committer le code ET les `.dvc` files ensemble
- ✅ Documenter les scripts avec des docstrings
- ✅ Utiliser des noms de fichiers explicites avec dates (ex: `data_2024-12-02.csv`)

### ❌ À ÉVITER

- ❌ Committer les gros fichiers de données dans Git
- ❌ Oublier de faire `dvc push` après `dvc add`
- ❌ Modifier manuellement les fichiers `.dvc`
- ❌ Supprimer les fichiers de `data/` sans DVC
- ❌ Lancer plusieurs entraînements sans MLflow tracking
- ❌ Hardcoder les chemins (utiliser `Path` de pathlib)

## 🔧 Commandes Utiles

```bash
# Infrastructure
make up              # Démarrer tous les services
make down            # Arrêter tous les services
make logs            # Voir les logs

# DVC
source scripts/export_env.sh  # Exporter les credentials
make dvc-status      # État des données
make dvc-pull        # Récupérer les données
make dvc-push        # Envoyer les données
make dvc-add FILE=x  # Tracker un fichier

# Git
git status           # Voir ce qui a changé
git add .            # Ajouter tous les changements
git commit -m "msg"  # Committer
git push             # Pousser vers GitHub

# Python
poetry install       # Installer les dépendances
poetry add <package> # Ajouter une dépendance
poetry run python x  # Exécuter un script
```

## 📚 Ressources

- [Guide DVC](./dvc-setup.md) - Détails sur le versioning des données
- [Configuration](./configuration.md) - Variables d'environnement
- [Airflow Docs](https://airflow.apache.org/docs/) - Orchestration
- [MLflow Docs](https://mlflow.org/docs/latest/index.html) - Tracking ML

## 🆘 Troubleshooting

### "DVC ne trouve pas mes credentials"
```bash
source scripts/export_env.sh
```

### "Git track mes fichiers de données"
```bash
# Vérifier le .gitignore
git check-ignore -v data/raw/mon_fichier.csv
# Si pas ignoré, vérifier que le .gitignore est correct
```

### "Mon DAG Airflow n'apparaît pas"
```bash
# Vérifier les logs
make logs
# Le fichier doit être dans airflow/dags/
# Et avoir une structure DAG valide
```

### "MLflow ne sauvegarde pas mes runs"
```bash
# Vérifier que MLflow tourne
curl http://localhost:5001
# Vérifier que tu utilises mlflow.start_run()
```
