"""Batch-specific admission. No host launcher or command execution lives here."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Mapping, TypeVar

MODE = 'lnkreport-r2-fuse-verification'
VERSION = f'{MODE}/2'
PACKAGE_ID = 'lnkreport-r2-v3-fuse-isolation-probe-20270101'
LEDGER = 'lnkreport_r2_fuse_verification'
TARGET = '/opt/code/lnkreport'
EVIDENCE_ROOT = '/opt/code/logs/lnkreport-r2-v3-fuse-isolation-probe-20270101-project'
HELPER = '/usr/bin/fusermount3'
DEVICE = '/dev/fuse'
_ACTIONS = ('exclusive-mount', 'probe', 'exclusive-ordinary-unmount')

T = TypeVar('T')
_STATIC_PROOFS = (
    'no_prior_consumption', 'trusted_parent_path', 'canonical_paths', 'mount_absent',
    'isolation_constraints_verified', 'helper_verified', 'device_verified',
    'sealed_commands_verified',
)
_RUNTIME_PROOFS = (
    'namespace_handle_verified', 'namespace_isolated', 'parent_mount_verified',
    'propagation_isolated', 'exclusive_path_verified', 'mount_absent',
    'helper_verified', 'device_verified', 'protected_surfaces_isolated',
)
_RUNTIME_IDENTITIES = ('namespace_id', 'parent_mount_id', 'mount_path_identity')


@dataclass(frozen=True)
class BoundResources:
    mount_path: str
    namespace_id: str
    parent_mount_id: str
    mount_path_identity: str
    device_identity: str
    helper_identity: str


class AdmissionDenied(ValueError):
    """No launch is allowed; an uncertain claim must not be retried."""


class ConsumedAdmissionDenied(AdmissionDenied):
    """The durable reservation exists; the mount callback was not invoked."""

    def __init__(self, stage: str, reason: str):
        self.stage = stage
        super().__init__(f'{stage}: {reason}')


class ClaimAlreadyExists(AdmissionDenied):
    """An earlier attempt owns the claim; do not issue a new unconsumed receipt."""


class ClaimUncertain(AdmissionDenied):
    """Claim was created but durability is unconfirmed; do not retry or report unconsumed."""


def selects_branch(package: Mapping[str, object]) -> bool:
    """Route even conflicting batch declarations here, never to a legacy mode."""
    version = package.get('executor_protocol_version')
    return (
        package.get('execution_mode') == MODE
        or (isinstance(version, str) and version.startswith(f'{MODE}/'))
        or package.get('package_id') == PACKAGE_ID
        or LEDGER in package
    )


def package_digest(package: dict) -> str:
    data = json.dumps(package, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _sha(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def _exact(field: str, actual: object, expected: object) -> None:
    if actual != expected or type(actual) is not type(expected):
        raise AdmissionDenied(f'{field}: missing or mismatched')


def _validate(package: dict, released_sha256: str, owner_authorization_ref: str,
              observed: Mapping[str, object]) -> dict:
    expected = {
        'execution_mode': MODE, 'executor_protocol_version': VERSION,
        'package_id': PACKAGE_ID, 'package_status': 'released', 'company_id': 'lanlnk',
        'product_id': 'lnkreport', 'target_repo': TARGET, 'change_policy': 'none',
        'allowed_change_ids': [],
    }
    for field, value in expected.items():
        _exact(field, package.get(field), value)
    if set(package) != set(expected) | {'owner_authorization', 'resources', 'input_sha256'}:
        raise AdmissionDenied('unexpected or missing envelope fields')
    if not isinstance(owner_authorization_ref, str) or not owner_authorization_ref.strip():
        raise AdmissionDenied('no independently trusted Owner authorization')
    _exact('owner_authorization', package.get('owner_authorization'), {
        'reference': owner_authorization_ref, 'package_id': PACKAGE_ID,
        'executor_protocol_version': VERSION, 'actions': list(_ACTIONS),
    })
    try:
        actual_digest = package_digest(package)
    except (TypeError, ValueError) as exc:
        raise AdmissionDenied('invalid JSON envelope') from exc
    if not _sha(released_sha256) or actual_digest != released_sha256:
        raise AdmissionDenied('release digest mismatch')
    resources = package.get('resources')
    if not isinstance(resources, dict) or set(resources) != {
        'helper', 'device', 'evidence_root', 'mount_path', 'device_identity', 'helper_identity',
    }:
        raise AdmissionDenied('invalid resource envelope')
    for name, value in {'helper': HELPER, 'device': DEVICE, 'evidence_root': EVIDENCE_ROOT}.items():
        _exact(name, resources[name], value)
    mount = resources['mount_path']
    if not isinstance(mount, str) or '\x00' in mount:
        raise AdmissionDenied('invalid mount path')
    path = PurePosixPath(mount)
    if str(path) != mount or '..' in path.parts or not path.is_relative_to(EVIDENCE_ROOT) or mount == EVIDENCE_ROOT:
        raise AdmissionDenied('mount path is not canonical and exclusive to this batch')
    for name in ('device_identity', 'helper_identity'):
        if not isinstance(resources[name], str) or not resources[name].strip():
            raise AdmissionDenied(f'{name}: missing identity')
    if not isinstance(observed, Mapping):
        raise AdmissionDenied('no trusted read-only observations')
    _exact('observed resources', observed.get('resources'), resources)
    for proof in _STATIC_PROOFS:
        if observed.get(proof) is not True:
            raise AdmissionDenied(f'{proof}: unproved')
    digests = package.get('input_sha256')
    if (not isinstance(digests, dict) or not {'helper', 'commands'} <= digests.keys()
            or not all(isinstance(k, str) and k.strip() and _sha(v) for k, v in digests.items())):
        raise AdmissionDenied('missing or invalid input digest envelope')
    _exact('observed input digests', observed.get('input_sha256'), digests)
    if set(observed) != {'resources', 'input_sha256', *_STATIC_PROOFS}:
        raise AdmissionDenied('unexpected read-only preflight observations')
    return dict(resources)


def _bind(resources: dict, observation: Mapping[str, object]) -> BoundResources:
    if not isinstance(observation, Mapping) or set(observation) != {
        *_RUNTIME_IDENTITIES, *_RUNTIME_PROOFS, 'resources',
    }:
        raise AdmissionDenied('missing or unexpected runtime observations')
    _exact('runtime resources', observation['resources'], resources)
    for proof in _RUNTIME_PROOFS:
        if observation[proof] is not True:
            raise AdmissionDenied(f'{proof}: unproved')
    identities = {name: observation[name] for name in _RUNTIME_IDENTITIES}
    for name, identity in identities.items():
        if not isinstance(identity, str) or not identity.strip():
            raise AdmissionDenied(f'{name}: missing actual identity')
    return BoundResources(mount_path=resources['mount_path'],
                          device_identity=resources['device_identity'],
                          helper_identity=resources['helper_identity'], **identities)


def _claim(directory: Path, digest: str) -> None:
    """Never clear an occupied claim, including one left by an interrupted write."""
    created = False
    try:
        dirfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            directory_stat = os.fstat(dirfd)
            if directory_stat.st_uid != os.geteuid() or stat.S_IMODE(directory_stat.st_mode) & 0o077:
                raise AdmissionDenied('claim directory is not private to the controller')
            fd = os.open(f'{PACKAGE_ID}.claim', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=dirfd)
            created = True
            with os.fdopen(fd, 'w', encoding='ascii') as claim:
                claim.write(f'{VERSION} {digest}\n')
                claim.flush()
                os.fsync(claim.fileno())
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    except FileExistsError as exc:
        if not created:
            raise ClaimAlreadyExists('consumption claim already exists') from exc
        raise ClaimUncertain('consumption claim durability unconfirmed') from exc
    except OSError as exc:
        if created:
            raise ClaimUncertain('consumption claim durability unconfirmed') from exc
        raise AdmissionDenied('consumption claim could not be opened') from exc


def dispatch(package: dict, *, released_sha256: str, owner_authorization_ref: str,
             observed: Mapping[str, object], claim_directory: Path,
             prepare: Callable[[], None], observe_bound: Callable[[], Mapping[str, object]],
             mount_once: Callable[[BoundResources], T]) -> T:
    """Claim before preparation; bind and recheck before the sole mount callback.

    Only trusted, sealed callbacks are admissible. The claim directory and its
    ancestors must already be trusted and persistent across invocations. Future
    controllers must hold the verified handles through use, account for all
    preparation/cleanup effects, and never retry. This module has no host adapter.
    """
    resources = _validate(package, released_sha256, owner_authorization_ref, observed)
    if not all(callable(callback) for callback in (prepare, observe_bound, mount_once)):
        raise AdmissionDenied('missing sealed callbacks')
    _claim(claim_directory, released_sha256)
    try:
        if prepare() is not None:
            raise AdmissionDenied('preparation callback did not confirm success')
    except Exception as exc:
        raise ConsumedAdmissionDenied('preparation', 'resource preparation failed') from exc
    try:
        bound = _bind(resources, observe_bound())
        if bound != _bind(resources, observe_bound()):
            raise AdmissionDenied('runtime identity drift before use')
    except AdmissionDenied as exc:
        raise ConsumedAdmissionDenied('second-gate', str(exc)) from exc
    except Exception as exc:
        raise ConsumedAdmissionDenied('second-gate', 'runtime observation failed') from exc
    return mount_once(bound)
