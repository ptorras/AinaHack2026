#!/bin/sh
# HTTPS certificate for the Word add-in's dev server (https://localhost:5174): Word only loads
# add-ins over HTTPS (#106). Adapted from the #36 prototype.
#   scripts/word-cert.sh           create src/word-addin/certs/localhost.{key,crt}
#   scripts/word-cert.sh --trust   also trust it in your login keychain (asks for your password)
set -e
cd "$(dirname "$0")/../src/word-addin"
mkdir -p certs
if [ ! -f certs/localhost.crt ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
    -keyout certs/localhost.key -out certs/localhost.crt \
    -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,digitalSignature,keyCertSign" \
    -addext "extendedKeyUsage=serverAuth"
  echo "Created src/word-addin/certs/localhost.crt"
fi
if [ "$1" = "--trust" ]; then
  security add-trusted-cert -r trustRoot -k "$HOME/Library/Keychains/login.keychain-db" certs/localhost.crt
  echo "Certificate trusted in the login keychain."
fi
