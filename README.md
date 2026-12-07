# PharmaSentinel AI

**Track. Verify. Protect.**

AI Integrated Surveillance Framework for Ensuring Integrity and Traceability in High-Risk Drug Distribution

An academic engineering prototype developed at Vishwakarma Institute of Technology, Pune. It demonstrates pharmaceutical supply-chain traceability using shared cloud data, simulated telemetry, blockchain evidence and AI-assisted surveillance.

> Academic demonstration only. All pharmaceutical entities, documents, patient records and regulatory decisions are fictional. This project is not connected to CDSCO or any government service and is not a validated medical or regulatory product. GPS, sensor readings and fingerprint confirmation are simulated.

## Demo and Android app

- Web: [PharmaSentinel AI](https://pharmasentinel-ai.web.app)
- Android: see the repository's Releases page for the signed APK once published.
- The web frontend is hosted on Firebase Hosting. The backend, blockchain, AI and private file storage run on the demonstration host and are available only during supervised demo sessions. An offline-server message outside those sessions is expected.
- Android 7.0 or later (minimum API 24), application ID `com.pharmasentinel.ai`.

## Features

- Six role portals: manufacturer, warehouse, driver, distributor, pharmacy and academic regulator.
- Product specifications, batch management, carton QR verification, FEFO allocation, FIFO transport assignment, custody, partial receipts and individual dispensing.
- Simulated GPS, temperature and humidity monitoring, quality holds and alerts.
- Firebase Authentication, server-side role and organisation authorization, private document access and quota protection.
- Private Hyperledger Besu QBFT network, Solidity smart contracts and durable event anchoring.
- Isolation Forest anomaly assessment, Tesseract OCR, NetworkX graph analysis and compliance assessment, supporting human review rather than automatic sanctions.

## Architecture

```mermaid
flowchart TD
  W[Flutter Web] --> G[HTTPS Gateway]
  A[Flutter Android] --> G
  W --> F[Firebase Authentication]
  A --> F
  G --> B[FastAPI]
  B --> D[Firestore and RTDB]
  B --> L[Private Besu QBFT network]
  B --> I[ML, OCR and Graph Analysis]
  B --> S[Private File Storage]
```

## Technology stack

Flutter / Dart · Python / FastAPI · Firebase Authentication, Firestore, Realtime Database and classic Hosting · Hyperledger Besu / Solidity · scikit-learn · Tesseract / OpenCV · NetworkX · Tailscale Funnel (controlled demo access).

## Verification baseline

Stage 13 reported 373 backend, 236 Flutter, 19 Solidity and 8 isolated Besu tests passed (636 total); its browser regression reported 76 successful checks. The original operational blockchain had 200 confirmed application events at the Stage 13 checkpoint. Stage 14 produced a signed Android APK, and the project owner reported all 11 manual physical-device checks passed. These are checkpoint results; subsequent regression results must be recorded separately.

## Local development and setup

See [Local development and deployment notes](docs/LOCAL_DEVELOPMENT.md) for the offline preview, isolated tests, synthetic-data regeneration and configuration guidance. Owner-specific production startup scripts are redacted reference templates, not executable in this checkout. Clean-clone full-stack acceptance remains pending. See [publication verification status](docs/PUBLICATION_VERIFICATION.md) for the distinction between historical results and this sanitized source snapshot.

## Limitations

- Academic prototype; research models and document assessments use synthetic data and do not establish real-world clinical or regulatory performance.
- No physical IoT hardware or actual biometric collection.
- The operational ledger is Hyperledger Besu, not Hyperledger Fabric.
- The demonstration uses free service allowances and a local host; no unlimited throughput or continuous backend availability is promised.

## Credits and licensing

This source snapshot is prepared for academic review. Team contribution details, institutional publication permission and the project licence must be confirmed by the project owners before public distribution. No project-wide open-source licence is granted by this snapshot. Retain all third-party licence and attribution files for included assets and dependencies. In particular, preserve the attribution and licence notices for the bundled map boundaries and fonts. Do not select an open-source licence until the project owners agree.
