import urllib.error
import urllib.parse
import urllib.request

from . import __version__
from .errors import HpError

MAX_BYTES = 10 * 1024 * 1024


def masked(url):
    """URL sans query string : le jeton icalsecurise ne doit jamais sortir."""
    p = urllib.parse.urlsplit(url)
    port = f":{p.port}" if p.port else ""
    return f"{p.scheme}://{p.hostname}{port}{p.path}"


class _MemeHote(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if new.scheme != "https" or new.hostname != old.hostname:
            raise HpError("redirection vers un autre hôte refusée")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, etag=None, last_modified=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": f"hpsync/{__version__}"})
    if etag:
        req.add_header("If-None-Match", etag)
    if last_modified:
        req.add_header("If-Modified-Since", last_modified)
    opener = urllib.request.build_opener(_MemeHote)
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read(MAX_BYTES + 1)
            meta = {
                "etag": r.headers.get("ETag"),
                "last_modified": r.headers.get("Last-Modified"),
            }
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, {}
        raise HpError(f"le serveur répond {e.code} ({masked(url)})") from None
    except HpError:
        raise
    except (urllib.error.URLError, OSError, ValueError) as e:
        raison = getattr(e, "reason", e)
        raise HpError(f"flux injoignable ({masked(url)}) : {type(raison).__name__}") from None
    if len(body) > MAX_BYTES:
        raise HpError("flux trop gros, abandon")
    return body, meta
