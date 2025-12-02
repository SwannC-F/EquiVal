#!/bin/bash
# Export environment variables from .env for current shell session
# Usage: source scripts/export_env.sh

set -a  # automatically export all variables
source .env
set +a

echo "✓ Environment variables exported from .env"
echo "  AWS_ACCESS_KEY_ID: ${AWS_ACCESS_KEY_ID}"
echo "  DVC_BUCKET: ${DVC_BUCKET}"
echo "  DVC_ENDPOINT_URL: ${DVC_ENDPOINT_URL}"
