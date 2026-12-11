#!/bin/sh
# Create a self-signed certificate for https://localhost:3000 (Word requires HTTPS for add-ins).
# Trusting it in the login keychain may ask for your password.
set -e
cd "$(dirname "$0")"
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout certs/localhost.key -out certs/localhost.crt \
  -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,digitalSignature,keyCertSign" \
  -addext "extendedKeyUsage=serverAuth"
if [ "$1" = "--trust" ]; then
  security add-trusted-cert -r trustRoot -k "$HOME/Library/Keychains/login.keychain-db" certs/localhost.crt
  echo "Certificate trusted in the login keychain."
fi
