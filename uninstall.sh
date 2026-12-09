#!/bin/sh
# Désinstalle hpsync (Linux et macOS). La configuration et l'historique sont conservés.
set -u

DOSSIER="$HOME/.local/share/hpsync-app"
BIN="$HOME/.local/bin"

if [ -x "$DOSSIER/bin/hpsync" ]; then
    "$DOSSIER/bin/hpsync" auto off >/dev/null 2>&1 || true
fi
rm -f "$BIN/hpsync" "$BIN/hpsync-gui"
rm -rf "$DOSSIER"

echo "hpsync est désinstallé."
echo "Votre configuration et votre historique sont conservés. Pour tout effacer :"
if [ "$(uname -s)" = "Darwin" ]; then
    echo "  rm -rf \"$HOME/Library/Application Support/hpsync\""
else
    echo "  rm -rf \"\${XDG_CONFIG_HOME:-\$HOME/.config}/hpsync\" \"\${XDG_DATA_HOME:-\$HOME/.local/share}/hpsync\""
fi
echo "Le mot de passe d'agenda reste dans le trousseau du système (entrées hpsync et hpsync-smtp)."
