# Local development and deployment notes

The publication candidate source is separate from the owner's operational state. No cloud credentials, original chain keys or databases, signing keys, uploaded files, trained-model cache, or private accounts are distributed. The original installation has not been changed.

## Fastest local preview: offline Flutter web

Install Git, a compatible Flutter SDK (Dart constraint is ^3.13.5 in `frontend/pubspec.yaml`), and Chrome. In PowerShell, from the repository root:

```powershell
cd frontend
flutter pub get
flutter run -d chrome --dart-define=APP_MODE=mock
```

Mock mode uses fictional in-memory data and is not the live deployment. Do not enter real patient information or real account credentials into the mock application.

## Local automated tests and emulator setup (Windows)

Install Python 3.10+, Node.js LTS compatible with the pinned Firebase CLI, and Java 21+ for Firebase emulators. Android builds use JDK 17; Besu 26.11.3 uses its separately installed Java 25 runtime. Keep these toolchains distinct. See `FIREBASE_SETUP.md`, `API_SETUP.md`, `BLOCKCHAIN_SETUP.md`, `ML_ARCHITECTURE.md` and `OCR_ARCHITECTURE.md` for implementation details; some describe earlier development checkpoints.

The Firebase CLI manifest is in `tools/firebase/package.json` (15.37.0). From a fresh checkout, in a new PowerShell session with no operational services running or production credential variables set:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\scripts\setup.ps1
.\scripts\run-tests.ps1 -FrontendOnly
```

The full backend and chain acceptance requires the isolated emulators and disposable test chains. The backend test script uses `firebase.test.json`; the dedicated Besu test uses chain 2026119. Never run a test against the live chain 2026118. The legacy development `start-all.ps1` and blockchain setup scripts were written before the operational writer guard was introduced: their default local chain identity is 2026118, which is now protected. A fresh full-stack local ledger demo needs a distinct disposable chain configuration; do not bypass the guard or copy the owner's authority file. The source-only package has not yet been verified in a clean-clone end-to-end run.

## Regenerating research artifacts

Use `scripts/ml-generate.ps1`, `scripts/ml-train.ps1` and `scripts/ml-evaluate.ps1` with the documented synthetic data settings. The original trained model files and operational exports are deliberately excluded. See the ML architecture and evaluation notes. Use the official Tesseract setup procedure and retain data/font attribution. Do not claim that regenerated models are identical to the operational models without validating their hashes and metrics.

## Native Android and production configuration

`frontend/android` contains the native Android project, app ID `com.pharmasentinel.ai`. The public signed APK is a separate release asset; building your own APK requires your own private signing key and Firebase Android registration. Never reuse the owner's private signing material. Configure Firebase SDK options using the `--dart-define` values in `frontend/lib/core/app_config.dart`; web and Android API keys must be separately restricted. Production needs HTTPS, the gateway, and a private backend configuration. The deployed website and APK rely on the original demonstration host and are available only during supervised sessions.

Owner-specific operational scripts are retained as redacted reference templates in `docs/deployment-templates/`; they are intentionally not runnable from this checkout. The security checks in the application itself have not been weakened. Set up your own separate cloud and chain infrastructure before adapting these templates. Do not point another installation at the owner's live project or chain.

The existing project README gives historical test and deployment results, not a guarantee that a newly cloned repository has passed the same tests. The Firebase CLI direct dependency is pinned but the npm lockfile has not been regenerated in this snapshot. Android wrapper scripts and JAR are intentionally tracked; verify the wrapper provenance against the official Gradle wrapper verification procedure before public redistribution. Publication requires final inspection, asset rights review, and team permission.
