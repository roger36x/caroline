"""Caller proof for `caroline-agent`; deliberately not interchangeable with peer notices.

Session ids are public. The proof binds one request (method, path with the calling
session id, and body) to the capability Caroline injected into that session's engine
process, without ever putting the capability itself on HTTP.
"""
import hmac

HEADER = 'X-Caroline-Agent-Run'
_DOMAIN = b'caroline.agent.run.v1\0'


def request_proof(key, method, path, raw=b''):
    message = _DOMAIN + method.upper().encode() + b'\0' + path.encode() + b'\0' + raw
    return hmac.digest(key.encode(), message, 'sha256').hex()
