import hmac
import os
from fastapi import Header, HTTPException


def require_operator(x_operator_token: str | None = Header(default=None)) -> str:
    expected = os.getenv('OPERATOR_TOKEN', '')
    if not expected:
        raise HTTPException(503, 'operator authorization is not configured')
    if not x_operator_token or not hmac.compare_digest(x_operator_token, expected):
        raise HTTPException(401, 'operator authorization required')
    return 'operator'


def read_guard(x_operator_token: str | None = Header(default=None)) -> str:
    return require_operator(x_operator_token)
