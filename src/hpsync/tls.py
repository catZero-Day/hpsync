"""Certificats pour HTTPS et pour le mail : ceux du système.

Un Python de python.org sous macOS n'a pas les siens tant qu'on n'a pas lancé « Install Certificates.command » :
sans le système, le flux, la mise à jour et le mail échoueraient en SSLCertVerificationError.
Le système contient aussi les certificats qu'un antivirus ou un réseau d'entreprise y ajoute."""

import ssl

AIDE = "certificat du serveur refusé (heure de l'ordinateur fausse, antivirus ou réseau qui inspecte le chiffrement ?)"


def contexte():
    """Un contexte TLS qui vérifie le certificat et le nom du serveur avec les certificats du système."""
    try:
        import truststore

        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # truststore absent, ou plateforme qu'il ne prend pas en charge
        ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx
