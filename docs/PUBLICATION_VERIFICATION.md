# Publication verification status

## Evidence as of December 7, 2026

- The project owner's Stage 13 checkpoint reports 636 successful automated tests (373 backend, 236 Flutter, 19 Solidity, 8 isolated Besu), with 76 successful browser checks. These are historical results, not a rerun on this sanitized snapshot.
- The owner reported successful signed APK compilation, installation and all 11 physical-device acceptance checks, including a fresh mobile-browser login.
- The previously reported APK SHA-256 is `cbe2593d3a17f0fba074b4c666326afdfcc0ff8f17c61f6680828232d10d9128`. The APK itself is not in this source archive; verify it separately before distributing it.
- The uploaded 597-file sanitized source candidate was independently checked against its manifest: file names, lengths and SHA-256 hashes all matched. All 135 Python files parsed successfully; JSON files parsed successfully. A limited text scan did not detect standard PEM private-key blocks, Google API-key strings, JWTs or GitHub token formats. This is not a proof of absence of secrets, a security certification, or a full code audit.
- The publication copy subsequently corrected Android wrapper ignore rules, added generated-file ignore rules and clarified documentation. Application logic and runtime state were not changed by this follow-up.

## Outstanding before public distribution

- Run local Flutter tests and targeted backend tests in an isolated copy; record actual results. Full clean-clone emulator, ledger and release build acceptance remains unverified. Do not use the live operational chain or cloud credentials for these tests.
- Confirm the provenance and redistribution rights for the Gradle wrapper JAR and bundled assets, and confirm team/institutional publication permission. Retain third-party notices. The map attribution and font license files are present, but their presence alone does not verify all rights.
- The operational production scripts are redacted examples; the owner-specific deployment environment, signing key, trained models and private data are deliberately not supplied. The APK is the owner's signed demonstration build, not a binary reproduced from this sanitized snapshot.
- Legacy development startup scripts default to the protected operational chain ID 2026118. Do not disable its writer guard or reuse production authority. Use isolated test networks and configure a distinct disposable full-stack demo before claiming full reproducibility.
- Hyperledger Besu is implemented; faculty acceptance of Besu versus the earlier Hyperledger Fabric requirement remains a separate academic decision.

This is an academic prototype using fictional records, not a validated medical, regulatory or production system.
