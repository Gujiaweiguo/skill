# implementation-package-lifecycle Specification

## Purpose
Defines the lifecycle contract for implementation packages across issuing and executing sides: the four execution modes with their change-policy combination matrix, per-mode permission sets including the zero-write read-only-verification branch and the bounded isolated-effects controlled-verification branch, findings-type return shapes, the separation of issued / actually-consumed / current versions with the consumption guard and errata pattern, baseline-drift adjudication, and evidence-gated lifecycle advancement shared by package and return statuses.

## Requirements

### Requirement: Execution modes and change policies SHALL form a validated combination matrix
Packages SHALL resolve execution mode before change policy. Implementation modes retain autonomous-batch + consume-existing defaults; plan-and-apply or create-or-consume requires a closed allowed_change_ids list. Read-only mode SHALL accept none + [] and reject creation policies or nonempty change sets. Missing read-only fields SHALL resolve to none and [] without granting writes.

#### Scenario: Mode and policy parsed at preflight
- **WHEN** implementation modes declare policy and change IDs
- **THEN** preflight SHALL enforce consume-existing or create-or-consume and the existing closed-list requirements without widening permissions

#### Scenario: Legacy package without the fields
- **WHEN** execution_mode is absent on a legacy implementation package
- **THEN** autonomous-batch + consume-existing SHALL remain the compatible default

#### Scenario: Existing W1 read-only package
- **WHEN** read-only-verification declares change_policy:none and allowed_change_ids:[]
- **THEN** preflight SHALL accept this closed empty set and SHALL NOT reject the list merely because the field exists

#### Scenario: Omitted read-only policy fields
- **WHEN** mode is explicitly read-only-verification and policy or allowed_change_ids is omitted
- **THEN** only omitted fields SHALL resolve to none or []; explicit null or malformed values SHALL fail closed; consume-existing is accepted only as a legacy no-write alias and does not authorize applying changes

#### Scenario: Read-only package combined with a creation policy
- **WHEN** read-only mode declares create-or-consume or a nonempty allowed_change_ids set
- **THEN** preflight SHALL reject it; no implementation-mode default SHALL override the read-only mode

### Requirement: read-only-verification SHALL execute under a zero-write permission set
Read-only verification SHALL deny change creation, code/test modification, database writes/migrations, commit, archive, push, and docs writes. File reads and side-effect-free checks SHALL respect package scope; database reads need separate scope and connection authorization. Side-effect tests/checks SHALL be denied by default and require explicit prior authorization within the approved boundary. Before/after state checks SHALL NOT grant permission.

#### Scenario: Permission declaration in read-only mode
- **WHEN** a read-only-verification package passes preflight and the session outputs its permission declaration
- **THEN** change creation, code and test writes, database writes and migrations, commit, archive, push, and docs writes SHALL each be listed as denied, with read access granted

#### Scenario: Distinct read permissions
- **WHEN** read-only verification considers files, database queries, or checks
- **THEN** file reads and side-effect-free checks SHALL stay within package scope; database read-only queries additionally require connection authorization; file-read permission SHALL NOT imply database access

#### Scenario: Side-effect command authorization
- **WHEN** a test or check can produce side effects
- **THEN** explicit prior authorization SHALL cover the command and effects within the approved boundary; database writes/migrations remain denied; before/after state checks SHALL be evidence only and SHALL NOT replace authorization

#### Scenario: Verification session does not borrow write permission via the return
- **WHEN** findings are emitted through the package's return channel
- **THEN** the return emission SHALL NOT be treated as authorization to write the docs repository or any other authority

#### Scenario: No fabricated execution evidence
- **WHEN** a read-only verification return reports gate or test verdicts it did not produce
- **THEN** those verdicts SHALL be attributed to the archived evidence they copy from, and the return SHALL NOT contain feature commits, archive paths, or test-run claims of the verification session itself

### Requirement: Findings-type returns SHALL be legal for verification packages
An implementation-return for a `read-only-verification` package MAY carry an empty `changes` list, legal only when the package mode makes change execution impossible, and SHALL record the mode, the emptiness reason, findings with evidence anchors, verification scope and limits, and the standard boundary attestations. A verification return marks its package consumed on completion like an execution return; its findings MAY anchor a later package without transferring permissions.

#### Scenario: Read-only return with empty changes validates
- **WHEN** a verification return carries `changes: []`, the package mode, and the stated reason
- **THEN** schema validation SHALL report shape validity separately from manual protocol acceptance of mode, reason, scope, and findings

#### Scenario: Empty changes in an execution mode is a defect
- **WHEN** an `autonomous-batch` or `plan-and-apply` return reports `changes: []` without a mode-legal reason
- **THEN** manual protocol review SHALL flag missing execution evidence even if schema validation passes; no unrelated missing field SHALL be used to claim this rule is mechanically enforced

#### Scenario: Chained consumption of a verification return
- **WHEN** a later implementation package anchors its inputs to a verification return's findings
- **THEN** the later package SHALL hold its own independent authorization and inherit nothing from the verification package

### Requirement: Issued, consumed, and current package versions SHALL remain distinct facts
The version issued, the version actually consumed, and the current document version of a package SHALL be recorded as separate facts. A refresh of an unconsumed package SHALL record the version switch and the new version's applicability conditions. An already-consumed package SHALL NOT have its consumed bytes replaced; later corrections SHALL use an independent erratum or supplementary record preserving the actual consumption anchors (input hashes, consumed version, original errors).

#### Scenario: Consumed version differs from current package version
- **WHEN** a target executed a package at v1.0 while the package file has since advanced to v1.1
- **THEN** records SHALL state that v1.0 was actually consumed, keep the v1.0 anchors, and record the version switch as a separate fact pending owner disposition

#### Scenario: Erratum after consumption
- **WHEN** a consistency erratum is issued after execution has consumed a package
- **THEN** the erratum SHALL preserve the originally issued inputs, hashes, and stub history and SHALL NOT rewrite them as if the correction had been consumed at execution time

### Requirement: Consumption guards and indirect evidence SHALL have explicit limits
A docs-side pending stub with `package_consumed=false` alone SHALL NOT prove the target has not implemented; the consumption guard SHALL cross-check target-side evidence channels (existing returns, active changes, feature commits). Timestamps, logs, and commit ordering SHALL be evidence only of their own events. A historical byte match with an anchor SHALL NOT alone make current inputs applicable to continue execution; occurred scope or sequence deviations SHALL NOT be automatically ratified.

#### Scenario: Stub does not prove non-implementation
- **WHEN** the docs-side stub is pending with `package_consumed=false` but target-side commits or changes exist
- **THEN** the guard SHALL treat execution as possibly already occurred, cross-check the target evidence channels, and SHALL NOT re-issue or re-run on the stub alone

#### Scenario: Timestamps cannot prove preflight or authorization
- **WHEN** commit and log timestamps are compared to argue that a preflight started before or after a package issuance
- **THEN** the comparison SHALL be recorded as proving only the timestamps' own events, leaving preflight start and prior-authorization conclusions to explicit records or owner disposition

#### Scenario: Byte match does not imply current applicability
- **WHEN** an anchor reproduces exactly in committed history but the package has since been re-issued at a newer version
- **THEN** the historical byte match SHALL NOT by itself authorize continuing execution on the old inputs

### Requirement: Baseline drift SHALL follow a deterministic adjudication path
On an input-anchor mismatch at preflight, the executing session SHALL adjudicate deterministically: first whether the recorded anchor hash is reproducible in committed history (a transient hash in no commit is an issuance-side defect), then whether current HEAD or workspace has advanced past the anchor, then choose among content-level equivalence with a recorded discrepancy, callback for re-issuance, or halt. A byte match with history SHALL NOT skip the workspace-advanced check.

#### Scenario: Transient anchor hash
- **WHEN** an anchor hash matches no committed version of its file
- **THEN** the drift SHALL be classified as an issuance-side transient-anchor defect and escalated, not retried against the working tree

#### Scenario: Anchor valid but workspace advanced
- **WHEN** the anchor reproduces in history but the current HEAD has moved past it
- **THEN** the session SHALL perform the workspace-advanced check, record the chosen branch and evidence, and either verify content-level equivalence with a recorded discrepancy or pause and call back for re-issuance

### Requirement: Package and return lifecycle advancement SHALL be evidence-gated with explicit ownership
The executing side SHALL produce a complete return reporting execution facts without writing docs. The docs side SHALL verify that return before updating its package to executed, and complete per-item dispositions before advancing absorbed/reconciled. Package and return statuses SHALL remain separate facts; elapsed time SHALL NOT substitute for disposition or grant cross-repository writes.

#### Scenario: Absorption closes the package only after per-item disposition
- **WHEN** docs absorption finishes the PRD and status-board write-back for a return
- **THEN** the return SHALL be advanced to `absorbed` with per-item dispositions in the same batch, and the package SHALL be marked `reconciled` only after that

#### Scenario: Executed package with pending return
- **WHEN** a package is `executed` while its return remains `pending` or `reviewed`
- **THEN** neither status SHALL be inferred from the other and the missing side SHALL remain visible as an open obligation

#### Scenario: Executor reports completion without docs writes
- **WHEN** target execution finishes and emits a complete return via an authorized channel
- **THEN** the executor SHALL only report completion; docs SHALL verify the return before writing executed to its package, without inventing permission for the executor to edit that package

### Requirement: Controlled verification SHALL be a distinct non-apply execution mode

A controlled-verification package SHALL perform only its declared runtime verification and SHALL NOT create, modify, validate for application, or apply an OpenSpec change. It SHALL NOT modify product code or tests. Its mode and policy SHALL be explicit and SHALL NOT alter existing mode defaults.

#### Scenario: Controlled package passes mode preflight
- **WHEN** a released package declares `controlled-verification`, `change_policy: none`, and `allowed_change_ids: []`
- **THEN** preflight SHALL select the controlled verification branch, skip all implementation/apply phases, and retain the existing autonomous-batch, plan-and-apply, and read-only-verification semantics

#### Scenario: Controlled package has an invalid change policy
- **WHEN** a controlled-verification package declares a non-none policy, a nonempty change ID set, or malformed/null mode fields
- **THEN** preflight SHALL fail closed before any command with side effects runs

#### Scenario: Existing mode behavior remains compatible
- **WHEN** a legacy package omits its mode or declares any existing mode
- **THEN** it SHALL be processed according to the existing mode matrix without inference of controlled-verification permissions

### Requirement: Controlled verification SHALL require a closed isolated-effects manifest

Before execution, the package SHALL identify disposable isolated resources, exact commands, permitted effects, quantitative limits, evidence observations, cleanup actions, and stop conditions. Every effect SHALL be attributable to a listed resource and identity. Missing, unbounded, unverifiable, or undeclared effects SHALL block execution; before/after evidence SHALL NOT itself grant permission.

#### Scenario: Complete isolated manifest
- **WHEN** a released controlled-verification package passes preflight
- **THEN** its closed manifest SHALL bind resource identity and disposable status, commands and identities, permitted object/effect sets and limits, protected resources, before/after observations, cleanup/readback, and stop conditions to the package anchors

#### Scenario: Business or shared protected resource is selected
- **WHEN** a declared resource is a business database, an existing user/permission row set, an unisolated shared resource, or cannot be proven disposable and isolated
- **THEN** preflight SHALL deny the resource and stop before connecting or mutating it

#### Scenario: Runtime attempts an undeclared effect
- **WHEN** an operation exceeds a declared resource, object, command, count, time, or process limit, or a new side effect is observed
- **THEN** the executor SHALL stop the affected activity, preserve evidence, and report blocked/failed without silently broadening the manifest

### Requirement: Controlled verification SHALL use least-privilege, independently declared write permissions

The mode SHALL grant no general write permission. Each permitted effect on a named disposable resource SHALL be explicitly granted in the released package; omitted grants SHALL remain denied.

#### Scenario: Explicit test-resource permission declaration
- **WHEN** a released package explicitly grants selected setup, runtime, sampling, and cleanup operations for a named isolated resource
- **THEN** the executor SHALL declare each granted and denied permission before the first side effect and restrict commands, identities, and effects to those grants

#### Scenario: Permission is absent or too broad
- **WHEN** a required permission is absent, uses a wildcard/unbounded target, or cannot be separated from a protected resource
- **THEN** the executor SHALL deny the operation and stop before the side effect

#### Scenario: Irreducible protected writes
- **WHEN** a package attempts product code/test writes, OpenSpec writes, business database writes, existing user/permission row mutation, permission bypass, commit/archive/spec sync/push, or docs writes
- **THEN** the executor SHALL reject the package or operation; these permissions SHALL NOT be grantable by this mode

### Requirement: Controlled verification SHALL have a one-shot lifecycle and auditable return

A controlled verification package SHALL consume its one-shot window at the first declared side effect or runtime start, whichever occurs first. Its return SHALL distinguish preflight-blocked/unconsumed from window-consumed outcomes and record actual resource identities, commands and exit codes, observed effects, protected-resource comparisons, cleanup/readback outcomes, findings, evidence hashes, and limits without claiming implementation or archive results.

#### Scenario: Preflight blocks before consumption
- **WHEN** preflight fails before any declared side effect or runtime start
- **THEN** the return SHALL record the blocking stage, exit/result evidence, and `package_consumed: false`

#### Scenario: Runtime begins and later fails
- **WHEN** a declared side effect or runtime starts and the attempt later succeeds, fails, or is interrupted
- **THEN** the package SHALL remain consumed, the return SHALL record partial effects and cleanup status, and the same package SHALL NOT be rerun

#### Scenario: Verification completes without implementation
- **WHEN** controlled verification finishes without creating or applying a change
- **THEN** the return SHALL use a mode-specific verification result with no fabricated feature commit, archive, spec-sync, push, or implementation phase, and its findings SHALL grant no permission to later packages
