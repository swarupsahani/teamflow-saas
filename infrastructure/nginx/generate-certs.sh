#!/usr/bin/env sh
# Generates a self-signed TLS certificate for LOCAL DEVELOPMENT ONLY.
set -eu
mkdir -p infrastructure/nginx/certs
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout infrastructure/nginx/certs/server.key \
  -out infrastructure/nginx/certs/server.crt \
  -subj "/CN=localhost/O=TeamFlow Local Dev"
echo "Generated local TLS cert in infrastructure/nginx/certs/"
