from __future__ import annotations

import aiohttp

from .errors import ZteCertificateError, ZteError

TIMEOUT = aiohttp.ClientTimeout(total=15)


def ssl_option(fingerprint: str | None) -> aiohttp.Fingerprint | bool:
    return aiohttp.Fingerprint(bytes.fromhex(fingerprint)) if fingerprint else False


def transport_error(name: str, err: Exception) -> ZteError:
    if isinstance(err, aiohttp.ServerFingerprintMismatch):
        return ZteCertificateError(f"{name}: certificate changed")
    return ZteError(f"{name}: {type(err).__name__}: {err}")


async def fetch_fingerprint(session: aiohttp.ClientSession, url: str) -> str:
    # A pin that never matches makes aiohttp report the real one before sending anything.
    try:
        async with session.get(
            url, ssl=aiohttp.Fingerprint(bytes(32)), timeout=TIMEOUT, allow_redirects=False
        ):
            pass
    except aiohttp.ServerFingerprintMismatch as err:
        return err.got.hex()
    except (aiohttp.ClientError, TimeoutError) as err:
        raise transport_error("certificate", err) from err
    raise ZteError("no certificate")
