#!/bin/sh
# Installe hpsync pour l'utilisateur courant (Linux et macOS), sans droits administrateur.
# Relancer le script met hpsync à jour.
set -eu

# HPSYNC_REF : une version précise (par exemple v1.0.0) au lieu de la dernière (main).
SOURCE="${HPSYNC_SOURCE:-https://github.com/catZero-Day/hpsync/archive/${HPSYNC_REF:-main}.zip}"
DOSSIER="$HOME/.local/share/hpsync-app"
BIN="$HOME/.local/bin"

erreur() {
    echo "erreur : $*" >&2
    exit 1
}

PY=""
for candidat in python3.13 python3.12 python3.11 python3.14 python3 python; do
    if command -v "$candidat" >/dev/null 2>&1 &&
        "$candidat" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        PY="$candidat"
        break
    fi
done

if [ -z "$PY" ]; then
    if [ "$(uname -s)" = "Darwin" ]; then
        erreur "Python 3.11 ou plus récent est nécessaire. Téléchargez l'installeur macOS sur https://www.python.org/downloads/ (il inclut tkinter), installez-le, ouvrez un nouveau terminal, puis relancez ce script."
    fi
    erreur "Python 3.11 ou plus récent est nécessaire. Debian, Ubuntu : sudo apt install python3 python3-venv python3-tk"
fi

echo "Installation dans $DOSSIER"
mkdir -p "$DOSSIER"
"$PY" -m venv --clear "$DOSSIER" ||
    erreur "création de l'environnement impossible. Debian, Ubuntu : sudo apt install python3-venv"
"$DOSSIER/bin/python" -m pip install --quiet "$SOURCE" ||
    erreur "téléchargement ou installation impossible. Vérifiez la connexion."

mkdir -p "$BIN"
for nom in hpsync hpsync-gui; do
    ln -sf "$DOSSIER/bin/$nom" "$BIN/$nom"
done

case ":$PATH:" in
*":$BIN:"*) ;;
*)
    case "${SHELL:-}" in
    */zsh) profil="$HOME/.zshrc" ;;
    */bash) profil="$HOME/.bashrc" ;;
    *) profil="$HOME/.profile" ;;
    esac
    if ! grep -qs '\.local/bin' "$profil"; then
        printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >>"$profil"
        echo "Ajouté à $profil : export PATH=\"\$HOME/.local/bin:\$PATH\""
    fi
    echo "Ouvrez un nouveau terminal pour que la commande hpsync soit trouvée."
    ;;
esac

if ! "$DOSSIER/bin/python" -c "import tkinter" 2>/dev/null; then
    echo "tkinter est absent : la fenêtre (hpsync gui) ne s'ouvrira pas, la ligne de commande marche."
    if [ "$(uname -s)" = "Darwin" ]; then
        echo "  Installez Python depuis https://www.python.org/downloads/ (il inclut tkinter), ouvrez un nouveau terminal, puis relancez ce script."
        if command -v brew >/dev/null 2>&1; then
            echo "  Ou avec Homebrew : brew install python-tk"
        fi
    elif command -v apt >/dev/null 2>&1; then
        echo "  sudo apt install python3-tk"
    elif command -v dnf >/dev/null 2>&1; then
        echo "  sudo dnf install python3-tkinter"
    else
        echo "  installez le paquet tkinter de votre distribution"
    fi
fi

echo "hpsync est installé. Lancez : hpsync gui"
