#!/usr/bin/env bash

set -e

echo "╔══════════════════════════════════════════════════════════╗"
echo "║     🚀 Setup Initial - EquiVal Infrastructure          ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

# Vérifier si .env existe
if [ -f .env ]; then
    echo "⚠️  Le fichier .env existe déjà."
    echo "   Voulez-vous le réinitialiser ? (y/N)"
    read -r response
    if [[ "$response" =~ ^[Yy]$ ]]; then
        cp .env .env.backup.$(date +%Y%m%d_%H%M%S)
        echo "   ✓ Backup créé"
        cp .env.example .env
        echo "   ✓ .env réinitialisé depuis .env.example"
    else
        echo "   → Conservation du .env existant"
    fi
else
    echo "📝 Création du fichier .env..."
    cp .env.example .env
    echo "   ✓ .env créé depuis .env.example"
fi

echo ""
echo "📁 Création des dossiers de données..."
make init-data
echo "   ✓ Dossiers créés"

echo ""
echo "🐳 Démarrage des services Docker..."
make up

echo ""
echo "⏳ Attente du démarrage des services (5 secondes)..."
sleep 5

echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║                   ✅ Setup terminé !                     ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""
echo "🌐 Vos services locaux sont disponibles :"
echo ""
echo "   🗄️  MinIO Console:  http://localhost:9001"
echo "   🔬 MLflow UI:      http://localhost:5001"
echo "   🌊 Airflow UI:     http://localhost:8080"
echo ""
echo "💾 Configuration DVC :"
echo ""
echo "   DVC est configuré pour utiliser MinIO (S3-compatible) localement"
echo ""
echo "   Pour utiliser DVC, exportez les variables d'environnement :"
echo "      source scripts/export_env.sh"
echo ""
echo "   Ensuite utilisez :"
echo "      make dvc-add FILE=data/raw/fichier.csv"
echo "      make dvc-push"
echo "      make dvc-pull"
echo ""
echo "📚 Documentation complète :"
echo "   - Setup DVC:          docs/dvc-setup.md"
echo "   - Architecture:       docs/architecture.md"
echo "   - Configuration:      docs/configuration.md"
echo ""
echo "🎉 Bon développement !"
echo ""
