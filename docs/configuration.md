# Configuration de l'environnement

Ce fichier décrit les variables d'environnement utilisées dans le projet EquiVal.

## Fichiers de configuration

- `.env` : Fichier de configuration local (non versionné, contient vos secrets)
- `.env.example` : Template de configuration (versionné, valeurs par défaut)

## Variables d'environnement

### MinIO (Stockage S3-compatible)

- `MINIO_ROOT_USER` : Nom d'utilisateur administrateur MinIO
- `MINIO_ROOT_PASSWORD` : Mot de passe administrateur MinIO
- `MINIO_ENDPOINT` : URL interne du serveur MinIO

### AWS/S3

- `AWS_ACCESS_KEY_ID` : Access Key pour l'accès S3 (utilise les credentials MinIO)
- `AWS_SECRET_ACCESS_KEY` : Secret Key pour l'accès S3 (utilise les credentials MinIO)
- `AWS_REGION` : Région AWS (us-east-1 par défaut pour MinIO)

### DVC (Versioning de données)

- `DVC_BUCKET` : Nom du bucket S3 pour le stockage DVC (equival-dvc par défaut)
- `DVC_ENDPOINT_URL` : URL du endpoint S3 (http://localhost:9000 pour MinIO local)

### PostgreSQL

- `POSTGRES_USER` : Nom d'utilisateur PostgreSQL
- `POSTGRES_PASSWORD` : Mot de passe PostgreSQL
- `POSTGRES_DB` : Nom de la base de données
- `POSTGRES_HOST` : Hôte PostgreSQL (nom du service Docker)
- `POSTGRES_PORT` : Port PostgreSQL

### Airflow

- `AIRFLOW__CORE__EXECUTOR` : Type d'exécuteur Airflow (LocalExecutor par défaut)
- `AIRFLOW__CORE__LOAD_EXAMPLES` : Charger ou non les DAGs d'exemple

### Buckets de stockage

- `BUCKET_RAW` : Nom du bucket pour les données brutes
- `BUCKET_CURATED` : Nom du bucket pour les données curées
- `BUCKET_FEATURES` : Nom du bucket pour les features
- `BUCKET_MODELS` : Nom du bucket pour les modèles

## Première utilisation

1. Copiez `.env.example` vers `.env` :
   ```bash
   cp .env.example .env
   ```

2. Modifiez les valeurs dans `.env` :
   - Changez tous les mots de passe par défaut
   - Adaptez les noms de buckets si nécessaire

3. Ne committez JAMAIS le fichier `.env` (il est déjà dans `.gitignore`)

## Sécurité

⚠️ **Important** :
- Ne partagez jamais votre fichier `.env`
- Changez les mots de passe par défaut en production
- Le fichier `.env` est automatiquement ignoré par git
