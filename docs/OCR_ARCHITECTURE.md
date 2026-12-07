# OCR architecture (Stage 9)

After every document upload, PharmaSentinel AI reads the stored file automatically with **Tesseract OCR**
and adaptive **OpenCV** preprocessing. It extracts the key fields and compares them with a **fictional
synthetic registry**. The best possible result is the sentence
**"Matched against the synthetic academic registry."** The system never says *verified*, *authentic* or
*approved*. It never contacts CDSCO or any real authority, and an OCR result never changes the Stage 4
document review: the regulator still decides.

Code: `backend/ocr/engine.py` (loading, quality, preprocessing, Tesseract), `backend/ocr/fields.py`
(field extraction and normalisation), `backend/ocr/assess.py` (registry comparison and outcome),
`backend/ocr/evaluate.py` (evaluation), `backend/app/intel.py` (background jobs).

## 1. Software (free, local)

| Item | Version / source |
|---|---|
| Tesseract | **5.4.0.20240606**, UB Mannheim Windows build from GitHub (`tesseract-ocr-w64-setup-5.4.0.20240606.exe`, 50,175,248 bytes, SHA-256 `c885fff6998e0608ba4bb8ab51436e1c6775c2bafc2559a19b423e18678b60c9`). Authenticode signer "Universität Mannheim"; Windows reported the signature chain as *not verified* (UnknownError), so the **pinned SHA-256 is the integrity check we rely on**. |
| Installation | portable: the installer is **unpacked** with 7-Zip into `tools\tesseract` (never run, nothing system-wide). `scripts\ocr-setup.ps1` repeats this with the checksum check. Language data: `eng`, `osd`. |
| OpenCV | `opencv-python-headless` 5.1.0.95 |
| PDF rendering | `pypdfium2` 5.15.2 (already used in Stage 4) |
| Python wrapper | `pytesseract` 0.3.13 is installed; the engine calls `tesseract.exe` directly as a subprocess with a timeout |

No paid OCR API and no cloud service is used. Document images never leave the laptop.

## 2. Safe loading (documents are untrusted)

* The file type is decided from the **first bytes** (`%PDF`, PNG, JPEG signatures), never from the name or
  the declared MIME type.
* PDF: at most **2 pages** are rendered at **200 dpi**, and at most **12 million pixels** per page (scaled
  down if larger). pypdfium2 renders only; no JavaScript or form actions run.
* Images: Pillow's decompression-bomb limit applies; EXIF rotation is honoured; the same pixel limit is
  enforced.
* Tesseract runs as a separate process with a **45-second timeout per page**. Nothing in the document is
  executed.
* Extracted text is treated as **untrusted data**. It is stored only in the OCR result (a short excerpt plus
  fields) and never written to logs.

## 3. Image quality and adaptive preprocessing

`engine.quality()` measures each page:
* **skew** (projection profile; ±10°);
* **contrast**, the 99th − 1st grey-level percentile. The 95th − 5th percentile was tried first, but on
  clean white pages it mistook them for low-contrast pages, so CLAHE and thresholding fired needlessly;
* **noise**, the mean difference to a 3×3 median blur;
* **sharpness**, the variance of the Laplacian.

Only the steps that the measurements call for are applied:

| Step | Applied when | Profile |
|---|---|---|
| deskew (rotate) | \|skew\| ≥ 0.75° | light, full |
| upscale ×1.5 + unsharp mask | sharpness < 150 (blur) | light, full |
| non-local-means denoising | noise > 6 | light, full |
| CLAHE contrast stretch | contrast < 120 | full only |
| adaptive Gaussian threshold | contrast < 120 or noise > 6 | full only |

The steps applied are recorded in every result, for example "none needed (clean page)" or
"deskew 3.1°". Tesseract settings: `--psm 6 --oem 1` (a uniform text block, LSTM engine), English.

**Choosing the profile:** the three profiles (`none`, `light`, `full`) were compared on the
**development** split (§7). `light` was chosen as the default (`PHARMA_OCR_PROFILE` can override it).
Binarisation in `full` damaged the thin fonts of the synthetic documents.

## 4. Field extraction and normalisation (`fields.py`)

Fields: `referenceNumber`, `holderName`, `holderReference`, `issuingAuthority`, `issueDate`, `expiryDate`,
`documentTitle` (→ type code).

* Each field is found by a **label pattern** that tolerates common OCR confusions (for example "lssued" for
  "Issued", 0/O, 1/l/I). A second set of **alternative labels** covers the other layout family (for example
  "Certificate No." instead of "Reference number").
* Values are cut at the first token, and fragments of the diagonal "SAMPLE" watermark are trimmed.
* **Reference normalisation is conservative:** upper case, spaces removed, and O→0, I/L/|→1, S→5 only
  **between digits**. Uncertain characters are never "corrected" in a way that could make a wrong number
  match. Registry lookup is an **exact match** on the normalised number; there is no fuzzy matching of
  reference numbers.
* Dates are parsed from several printed formats (e.g. `14 Jan 2029`, `14/01/2029`, `2029-01-14`) to ISO
  dates.
* Each field reports `raw`, `normalized`, `confidence` (the mean Tesseract word confidence of its words)
  and `method`.

## 5. Synthetic registry comparison (`assess.py`, rule version `ocr-assessment-1.0`)

The registry is the seeded `reference_registry` collection, which holds fictional entries only. The
assessment reads **only** `referenceNumber, holderName, typeCode, issuedAt, expiresAt, registryStatus`.
The registry's `groundTruth` and `expectedOutcome` fields are the answers kept for evaluation, and they are
**never read** by the assessment (a unit test checks this).

The first outcome that applies wins:

| Outcome | Condition | Meaning |
|---|---|---|
| `unreadable_document` | < 40 characters, or mean confidence < 35 | insufficient evidence for review. **Not a fraud finding** |
| `missing_required_field` | reference number or expiry date not found | review required |
| `insufficient_ocr_confidence` | a critical field read with confidence < 60 | review required |
| `unknown_reference` | the number is not in the synthetic registry | review required + finding |
| `registry_mismatch` | registry entry found, but holder (similarity < 0.85), dates or type differ, **or** the page differs from the details typed at upload | review required + finding |
| `expired_document` | everything matches, but the document or registry entry has expired | review required |
| `synthetic_registry_match` | everything matches | "Matched against the synthetic academic registry." |

Every result carries `officialVerification: false` and the disclaimer *"Synthetic academic registry only –
not a CDSCO or any official verification."* The UI adds that OCR confidence is a text-recognition signal,
not a probability that a document is authentic.

## 6. Background workflow (bound to the exact file version)

1. The upload or replacement commits exactly as in Stage 4. **After** the commit, `queue_ocr()` creates the
   job `ocr_assessments/<documentId>__v<version>__<sha256[:12]>__<configVersion>` with state `waiting` and
   queues it for the intel worker. The upload never waits for OCR.
2. The worker **claims** the job in a Firestore transaction (`waiting` / `retry_required` → `processing`,
   attempts + 1). A `processing` job older than 300 s counts as stale and can be claimed again after a
   crash.
3. Before OCR, the job checks that the document still has the **same version and SHA-256**. It downloads
   the file from the Storage emulator, verifies the downloaded bytes' SHA-256, then runs OCR, extraction and
   assessment.
4. The result is stored in the same job document (`completed`). On a transient error the job becomes
   `retry_required`; at most 3 automatic attempts are made after restarts. On a permanent error (for
   example an unsupported file) it becomes `failed`.
5. `unknown_reference` and `registry_mismatch` create one deterministic `surveillance_findings` entry
   (category `ocr_registry`) and one deduplicated regulator alert.

Properties checked by the tests:
* the same file version is **never processed twice** (same job ID; `run_ocr` on a completed job returns
  the stored result);
* a **replacement** (version 2) gets its own job, and version 1's result is never changed or reused;
* a result is never applied to a document whose version or file changed in the meantime;
* an authorised retry re-processes the same version without duplicating the finding;
* access: owner and regulator only (another organisation gets 403);
* OCR never changes the document's Stage 4 review status.

After a backend restart, `recover_ocr_jobs()` re-queues waiting, retry-required and stale jobs.

## 7. Evaluation (measured)

`backend/ocr/evaluate.py` renders **fictional documents** in three template families. Family B (PNG
layout) is the **development** split, used to choose the profile. Families A (PDF layout) and **C (a new
layout with alternative labels)** form the **test** split, used once for the final check. Content variants:
valid, wrong number, wrong expiry, expired, unknown reference, missing field. Degradations: none, rotated
(2–5°), blurred, noisy, low contrast, unreadable. Ground truth comes from the rendering, never from OCR.

**Development split** (36 documents, family B, run `ocr-20261201-103737`):

| Profile | CER | WER | Critical fields exact (ref. + expiry) | Outcome accuracy |
|---|---|---|---|---|
| none | 0.137 | 0.292 | 0.96 | 1.000 |
| **light** | 0.139 | 0.284 | **1.00** | **1.000** |
| full | 0.194 | 0.428 | 0.84 | 0.917 |

**Test split** (90 documents, families A + C, run `ocr-20261201-104921`):

| Profile | CER | WER | Reference no. | Expiry | Holder | Critical exact | Outcome accuracy | Problem detection P / R | Unreadable → review |
|---|---|---|---|---|---|---|---|---|---|
| none (no preprocessing) | 0.071 | 0.158 | 0.828 | 0.859 | 0.984 | 0.766 | 0.778 | 0.940 / 1.000 | 0.54 |
| **light (default)** | 0.113 | 0.236 | **0.984** | **0.984** | **1.000** | **0.969** | **0.967** | **1.000 / 1.000** | **0.92** |

Outcome accuracy by degradation (test): with preprocessing, rotated pages 100 % (without: **28 %**),
blurred 92 %, noisy 94 %, low contrast 100 %, unreadable correctly sent to review 92 % (without: 54 %).
By template: family A 98 % (none: 64 %), the new family C 96 % (none: 91 %).

**Honest reading:**
* Preprocessing clearly improves the **fields that matter** and the final outcomes, mainly through
  deskewing rotated pages.
* The whole-page **CER/WER is higher with preprocessing** (0.113 vs 0.071). Whole-page error counts
  include the watermark and decorative lines, which upscaling and denoising render differently. The
  critical fields are better, and the outcomes are what users see.
* No positive match was given to a problem document with the default profile (0 false positives).
  Without preprocessing there were 5.
* 1 test document with `light` (6 without) hit the per-page timeout and ended as `processing_failed`, i.e.
  sent to human review.
* Median time per document is 1.9 s; the 90th percentile is 26 s, because unreadable or very noisy pages
  take long. In the app, the OCR of a clean uploaded PDF took 2.5–3.5 s of engine time and finished about
  1 s after the upload response, in the background.
* These are synthetic, cleanly printed documents. Real scans, handwriting, stamps and other languages were
  not tested.

Re-run: `scripts\ocr-evaluate.ps1 -Split development|test|both`. Files: `docs/research/stage9/ocr-development/`
and `docs/research/stage9/ocr-test/`. A summary can be rebuilt from saved cases without re-running OCR:
`python -m ocr.evaluate --resummarise <report folder>`.

## 8. Limitations

* A synthetic registry and synthetic documents: the system cannot judge the authenticity of real documents.
* English only. Printed text only. No handwriting, stamps, seals or signatures (deliberately: none are real).
* Tesseract was obtained from the official UB Mannheim GitHub release. Its Windows signature chain could
  not be verified on this laptop; the pinned SHA-256 is documented above.
