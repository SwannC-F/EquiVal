# Equival — ML Infrastructure & Pipeline

Infrastructure ML complète avec versioning des données, orchestration et tracking d'expériences.

## 🎯 Services

1. **Ingestion** : Téléchargement de données depuis diverses sources
2. **Process** : Nettoyage, transformation et feature engineering
3. **Training** : Entraînement de modèles ML avec tracking MLflow

## 🛠️ Stack

- **DVC** : Versioning des données (Git pour la data)
- **MinIO/S3** : Stockage des données
- **Airflow** : Orchestration des pipelines
- **MLflow** : Tracking des expériences ML
- **PostgreSQL** : Base de données (métadonnées)
- **Poetry** : Gestion des dépendances Python

## 🚀 Quick Start

```bash
# 1. Installer
poetry install && make up

# 2. Tester le pipeline complet
# poetry run python services/ingestion/downloaders/example_yahoo.py
# poetry run python services/process/example_cleaning.py
# poetry run python services/training/example_train.py

# 3. Voir les résultats
# → MLflow: http://localhost:5001
# → Airflow: http://localhost:8080
```


## 📚 Documentation

- **[🏗️ Architecture](docs/architecture.md)** - Vue complète du projet, workflow et bonnes pratiques
- **[💾 DVC Setup](docs/dvc-setup.md)** - Versioning des données
- **[⚙️ Configuration](docs/configuration.md)** - Variables d'environnement

## 📁 Structure

```
services/
  ├── ingestion/      # Téléchargement données
  ├── process/        # Transformation données  
  └── training/       # Entraînement modèles

data/
  ├── raw/           # Données brutes (DVC)
  ├── curated/       # Données nettoyées (DVC)
  ├── features/      # Features ML (DVC)
  └── models/        # Modèles entraînés (DVC)

airflow/dags/        # Pipelines orchestration
```

## 🔄 Workflow

### Développement

```bash
# 1. Récupérer les données
source scripts/export_env.sh
make dvc-pull

# 2. Développer un service
vim services/ingestion/downloaders/ma_source.py
poetry run python services/ingestion/downloaders/ma_source.py

# 3. Versionner les nouvelles données
make dvc-add FILE=data/raw/nouvelles_donnees.csv
git add data/raw/*.dvc && git commit -m "feat: Add new data"
make dvc-push && git push
```

### Production (Airflow)

1. Créer un DAG dans `airflow/dags/`
2. Activer le DAG sur http://localhost:8080
3. Les pipelines s'exécutent automatiquement

## Prérequis
- Docker & Docker Compose
- Poetry
- Python 3.11+

## Configuration

### 🚀 Setup automatique (recommandé)

```bash
make setup
```

Cette commande fait automatiquement :
- Crée le fichier `.env` depuis `.env.example`
- Crée les dossiers de données
- Démarre tous les services locaux (MinIO, Postgres, MLflow, Airflow)

**Le setup configure automatiquement** :
- ✅ DVC initialisé avec remote S3 (MinIO)
- ✅ Tous les services Docker démarrés
- ✅ Structure de données créée

### ⚙️ Setup manuel

1. Copiez le fichier `.env.example` en `.env` :
```bash
cp .env.example .env
```

2. Mettez à jour `.env` avec vos credentials MinIO si besoin

## Installation / start (local)

### 🚀 Méthode rapide (tout-en-un)

```bash
# clone repo
git clone <repo_url> equival && cd equival

# install dependencies
poetry install

# setup complet automatique (includes DVC init)
make setup
```

### 📋 Démarrage quotidien

```bash
# Démarrer les services locaux
make up

# Pull les dernières données versionnées
make dvc-pull
```

### 🌐 Accès aux interfaces

| Service | URL | Authentification |
|---------|-----|------------------|
| **MinIO Console** | http://localhost:9001 | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` |
| **MLflow** | http://localhost:5001 | Aucune |
| **Airflow** | http://localhost:8080 | Aucune |

### 💾 Versioning des données avec DVC

```bash
# Ajouter un fichier au versioning
make dvc-add FILE=data/raw/my_dataset.csv

# Pousser vers le remote (MinIO/S3)
make dvc-push

# Récupérer les données
make dvc-pull

# Voir le statut
make dvc-status
```