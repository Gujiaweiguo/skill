"""Offline review vectors; the only launch callback is a mock."""
import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from threading import Barrier, Event
import unittest
from unittest.mock import Mock, patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / 'scripts'))
import lnkreport_r2_fuse_admission as gate


class AdmissionVectors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.package = {
            'execution_mode': gate.MODE, 'executor_protocol_version': gate.VERSION,
            'package_id': gate.PACKAGE_ID, 'package_status': 'released', 'company_id': 'lanlnk',
            'product_id': 'lnkreport', 'target_repo': gate.TARGET, 'change_policy': 'none',
            'allowed_change_ids': [], 'owner_authorization': {
                'reference': 'fixture-owner', 'package_id': gate.PACKAGE_ID,
                'executor_protocol_version': gate.VERSION,
                'actions': ['exclusive-mount', 'probe', 'exclusive-ordinary-unmount'],
            }, 'resources': {
                'helper': gate.HELPER, 'device': gate.DEVICE, 'evidence_root': gate.EVIDENCE_ROOT,
                'mount_path': f'{gate.EVIDENCE_ROOT}/mount', 'device_identity': 'dev-fixture',
                'helper_identity': 'helper-fixture',
            }, 'input_sha256': {'helper': '0' * 64, 'commands': '1' * 64, 'input': '2' * 64},
        }
        self.observed = copy.deepcopy({k: self.package[k] for k in ('resources', 'input_sha256')})
        self.observed.update(dict.fromkeys(gate._STATIC_PROOFS, True))
        self.runtime = dict.fromkeys(gate._RUNTIME_PROOFS, True) | {
            'namespace_id': 'actual-ns', 'parent_mount_id': 'actual-parent',
            'mount_path_identity': 'actual-path', 'resources': copy.deepcopy(self.package['resources']),
        }
        self.digest = gate.package_digest(self.package)
        self.prepare = Mock(return_value=None)
        self.observe_bound = Mock(return_value=self.runtime)
        self.mount = Mock(return_value='simulated')

    @property
    def claim(self):
        return self.directory / f'{gate.PACKAGE_ID}.claim'

    def execute(self, **overrides):
        inputs = dict(released_sha256=self.digest, owner_authorization_ref='fixture-owner',
                      observed=self.observed, claim_directory=self.directory, prepare=self.prepare,
                      observe_bound=self.observe_bound, mount_once=self.mount)
        return gate.dispatch(self.package, **(inputs | overrides))

    def reject(self, reason, *, claim_exists=False, **kwargs):
        with self.assertRaisesRegex(gate.AdmissionDenied, reason) as raised:
            self.execute(**kwargs)
        self.assertNotIsInstance(raised.exception, gate.ConsumedAdmissionDenied)
        self.prepare.assert_not_called()
        self.observe_bound.assert_not_called()
        self.mount.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [self.claim] if claim_exists else [])

    def test_A01_draft(self):
        self.package['package_status'] = 'draft'
        self.reject('package_status')

    def test_A02_authorization_missing_or_unrelated(self):
        self.reject('trusted Owner', owner_authorization_ref='')
        self.reject('owner_authorization', owner_authorization_ref='different-batch')
        self.package.pop('owner_authorization')
        self.reject('envelope fields')

    def test_A03_wrong_version_no_fallback(self):
        for version in ('controlled-verification/1', 'authorized-dev-db-verification/1',
                        f'{gate.MODE}/1', None):
            with self.subTest(version=version):
                self.package['executor_protocol_version'] = version
                self.assertTrue(gate.selects_branch(self.package))
                self.reject('executor_protocol_version')

    def test_A04_batch_and_changes(self):
        self.package['package_id'] = 'another-batch'
        self.reject('package_id')
        self.package['package_id'] = gate.PACKAGE_ID
        self.package['allowed_change_ids'] = ['unexpected']
        self.reject('allowed_change_ids')

    def test_A05_helper_and_command_digests_and_release_bytes(self):
        for key in ('helper', 'commands', 'input'):
            with self.subTest(key=key):
                observation = copy.deepcopy(self.observed)
                observation['input_sha256'][key] = '3' * 64
                self.reject('observed input digests', observed=observation)
        self.reject('release digest mismatch', released_sha256='0' * 64)

    def test_A06_interrupted_claim(self):
        self.reject('no_prior_consumption', observed=self.observed | {'no_prior_consumption': False})
        (self.directory / f'{gate.PACKAGE_ID}.claim').touch()
        self.reject('consumption claim', claim_exists=True)

    def test_old_version_claim_is_not_reused_or_overwritten(self):
        claim = f'{gate.MODE}/1 {"0" * 64}\n'
        self.claim.write_text(claim)
        self.reject('already exists', claim_exists=True)
        self.assertEqual(self.claim.read_text(), claim)

    def test_A07_unproved_read_only_constraints_or_premature_identity(self):
        for key in gate._STATIC_PROOFS:
            with self.subTest(key=key):
                self.reject(f'{key}: unproved', observed=self.observed | {key: False})
        self.reject('unexpected read-only', observed=self.observed | {'namespace_id': 'planned'})
        self.reject('observed resources', observed=self.observed | {'resources': {}})

    def test_L02_controlled_mode_cannot_authorize_batch_helper(self):
        self.package.update(execution_mode='controlled-verification',
                            executor_protocol_version='controlled-verification/1')
        self.assertTrue(gate.selects_branch(self.package))
        self.reject('execution_mode')
        self.assertFalse(gate.selects_branch({'execution_mode': 'controlled-verification',
                                              'executor_protocol_version': 'controlled-verification/1'}))
        protocol = (SKILL / 'references/execution-protocol.md').read_text()
        self.assertIn('| 提权 / 权限绕过 / 全局角色或类生产共享态变更 | denied | 永不可授予 |', protocol)

    def test_claim_precedes_prepare_and_racing_attempt_cannot_mount(self):
        start = Barrier(2, timeout=5)
        loser_denied = Event()

        def prepare():
            self.assertEqual(self.claim.read_text(), f'{gate.VERSION} {self.digest}\n')
            self.observe_bound.assert_not_called()
            self.mount.assert_not_called()
            self.assertTrue(loser_denied.wait(timeout=5))

        self.prepare.side_effect = prepare

        def attempt(_):
            start.wait()
            try:
                return self.execute()
            except gate.ClaimAlreadyExists:
                loser_denied.set()
                return 'denied'

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertCountEqual(results, ['simulated', 'denied'])
        self.prepare.assert_called_once_with()
        self.assertEqual(self.observe_bound.call_count, 2)
        self.mount.assert_called_once_with(gate.BoundResources(
            f'{gate.EVIDENCE_ROOT}/mount', 'actual-ns', 'actual-parent', 'actual-path',
            'dev-fixture', 'helper-fixture'))

    def test_missing_callback_does_not_consume(self):
        for callback in ('prepare', 'observe_bound', 'mount_once'):
            self.reject('missing sealed callbacks', **{callback: None})

    def test_untrusted_claim_directory_does_not_prepare(self):
        self.directory.chmod(0o755)
        self.reject('claim directory is not private')

    def test_claim_file_and_directory_are_synced_before_prepare(self):
        synced = []
        real_fsync = gate.os.fsync

        def fsync(fd):
            real_fsync(fd)
            synced.append('directory' if stat.S_ISDIR(gate.os.fstat(fd).st_mode) else 'file')

        def prepare():
            self.assertEqual(synced, ['file', 'directory'])

        self.prepare.side_effect = prepare
        with patch.object(gate.os, 'fsync', side_effect=fsync):
            self.assertEqual(self.execute(), 'simulated')
        self.mount.assert_called_once()

    def test_uncertain_claim_durability_never_prepares(self):
        with patch.object(gate.os, 'fsync', side_effect=OSError('simulated EIO')):
            with self.assertRaisesRegex(gate.ClaimUncertain, 'durability unconfirmed'):
                self.execute()
        self.reject('already exists', claim_exists=True)

    def test_preparation_failure_consumes_and_never_mounts(self):
        self.prepare.side_effect = RuntimeError('simulated interruption')
        with self.assertRaisesRegex(gate.ConsumedAdmissionDenied, 'preparation:'):
            self.execute()
        self.prepare.assert_called_once_with()
        self.observe_bound.assert_not_called()
        self.mount.assert_not_called()
        self.assertTrue(self.claim.is_file())

    def test_non_success_preparation_return_never_mounts(self):
        self.prepare.return_value = False
        with self.assertRaisesRegex(gate.ConsumedAdmissionDenied, 'preparation:'):
            self.execute()
        self.observe_bound.assert_not_called()
        self.mount.assert_not_called()
        self.assertTrue(self.claim.is_file())

    def test_second_gate_denies_missing_identity_or_drift_with_zero_mounts(self):
        vectors = [
            (self.runtime | {'namespace_handle_verified': False}, 'namespace_handle_verified'),
            ({k: v for k, v in self.runtime.items() if k != 'parent_mount_id'}, 'missing or unexpected runtime observations'),
            (self.runtime | {'parent_mount_id': 'drifted'}, 'runtime identity drift'),
            (self.runtime | {'mount_path_identity': 'replacement'}, 'runtime identity drift'),
            (self.runtime | {'propagation_isolated': False}, 'propagation_isolated'),
            (self.runtime | {'resources': {}}, 'runtime resources'),
            (OSError('readback failed'), 'runtime observation failed'),
        ]
        for i, (recheck, reason) in enumerate(vectors):
            with self.subTest(reason=reason):
                directory = self.directory / str(i)
                directory.mkdir(mode=0o700)
                self.prepare.reset_mock()
                self.observe_bound.side_effect = [self.runtime, recheck]
                with self.assertRaisesRegex(gate.ConsumedAdmissionDenied, f'second-gate: {reason}'):
                    self.execute(claim_directory=directory)
                self.prepare.assert_called_once_with()
                self.mount.assert_not_called()
                self.assertTrue((directory / self.claim.name).is_file())

    def test_fresh_process_cannot_reuse_claim_after_second_gate_stop(self):
        self.observe_bound.return_value = {}
        with self.assertRaises(gate.ConsumedAdmissionDenied):
            self.execute()
        self.mount.assert_not_called()
        completed = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), '--restart-fixture', str(self.directory)],
            capture_output=True, text=True, check=False, timeout=15,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(completed.stdout.strip(), 'existing claim rejected; zero callbacks')
        print(completed.stdout.strip(), flush=True)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--restart-fixture':
        fixture = AdmissionVectors()
        fixture.setUp()
        fixture.directory = Path(sys.argv[2])
        try:
            fixture.reject('already exists', claim_exists=True)
            print('existing claim rejected; zero callbacks')
        finally:
            fixture.doCleanups()
    else:
        unittest.main()
