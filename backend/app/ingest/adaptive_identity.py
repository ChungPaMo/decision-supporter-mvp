"""Authenticate the organization asserted by a trusted same-origin gateway."""
from base64 import urlsafe_b64decode
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest, new as hmac_new
import json
import re
from time import time

from fastapi import Request
from sqlalchemy import text

from app.config import get_settings
from app.errors import ApiError, ErrorCode


HEADER = 'X-Chungpamo-Mapping-Assertion'
AUDIENCE = 'chungpamo-adaptive-mapping'
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{1,39}')
ROLES = {'MEMBER', 'APPROVER', 'MANAGER'}


@dataclass(frozen=True)
class OrganizationActor:
    organization: str
    subject: str
    roles: frozenset[str]

    def require(self, role):
        if role not in self.roles:
            raise ApiError(403, ErrorCode.REQUEST_INVALID, 'This operation requires an authorized role.')


def verify_assertion(assertion, secret, now):
    try:
        payload, signature = assertion.split('.')
        if len(payload) > 2048 or not re.fullmatch(r'[A-Za-z0-9_-]+', payload) or not re.fullmatch(r'[0-9a-f]{64}', signature):
            raise ValueError
        expected = hmac_new(secret, f'chungpamo-v1.{payload}'.encode('ascii'), sha256).hexdigest()
        if not compare_digest(signature, expected):
            raise ValueError
        claims = json.loads(urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        if (set(claims) != {'aud', 'org', 'sub', 'roles', 'iat', 'exp'} or claims['aud'] != AUDIENCE
                or type(claims['iat']) is not int or type(claims['exp']) is not int
                or not claims['iat'] <= now < claims['exp'] <= claims['iat'] + 300
                or not IDENTIFIER.fullmatch(claims['org']) or not IDENTIFIER.fullmatch(claims['sub'])
                or not isinstance(claims['roles'], list) or not set(claims['roles']) <= ROLES
                or 'MEMBER' not in claims['roles']):
            raise ValueError
        return OrganizationActor(claims['org'], claims['sub'], frozenset(claims['roles']))
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
        raise ApiError(401, ErrorCode.REQUEST_INVALID, 'A verified organization session is required.') from None


def actor_for(request: Request):
    if hasattr(request.state, 'adaptive_actor'):
        return request.state.adaptive_actor
    settings = get_settings()
    actor = None
    if settings.adaptive_mapping_enabled:
        secret = settings.adaptive_mapping_assertion_secret
        if settings.persistence != 'postgres' or secret is None or len(secret.get_secret_value().encode()) < 32:
            raise ApiError(503, ErrorCode.PERSISTENCE_ERROR, 'Adaptive mapping identity is not configured.')
        asserted = request.headers.getlist(HEADER)
        actor = verify_assertion(asserted[0] if len(asserted) == 1 else '', secret.get_secret_value().encode(), int(time()))
    request.state.adaptive_actor = actor
    return actor


def require_dataset(actor, dataset):
    from app.db import get_engine
    from app.datasets import scope_error
    from sqlalchemy.exc import DBAPIError

    try:
        with get_engine().connect() as connection:
            status = connection.execute(text('''SELECT d.status FROM public.adaptive_workspace w
                JOIN public.dataset d ON d.dataset_id=w.dataset_id
                WHERE w.dataset_id=:dataset AND w.organization=:organization'''),
                {'dataset': dataset, 'organization': actor.organization}).scalar()
    except DBAPIError as error:
        raise scope_error(error) from None
    if status is None:
        raise ApiError(404, ErrorCode.DATASET_NOT_FOUND, 'Dataset not found.')
    if status != 'ACTIVE':
        raise ApiError(409, ErrorCode.DATASET_INACTIVE, 'Dataset is archived.')
