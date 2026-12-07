# Map data provenance (Stage 10)

The India map in the regulator's **India map** page is drawn from one bundled file. The app never calls a map
service, tile server or map API, and it needs no key or internet connection.

## 1. What is bundled

| File | Purpose |
|---|---|
| `frontend/assets/maps/india_states.geojson` | 36 polygons / multipolygons (28 states + 8 union territories), WGS84 longitude / latitude |
| `frontend/assets/maps/india_states.manifest.json` | provenance, version, licence, changes, pinned source checksums and the asset checksum |
| `frontend/assets/maps/ATTRIBUTION.txt` | attribution text shipped with the app |
| `frontend/assets/maps/DATAMEET_LICENSE_MIT.txt` | the source repository's licence file (code licence; data is CC BY 4.0, see §3) |

| Property | Value |
|---|---|
| Asset version | `india-states-2021-psc1-s2` |
| Asset SHA-256 | `3a357f60dd3a06a0d10d9dcec5d0746b8d32b68f72ff27762448401ca578e812` (365,173 bytes) |
| Regions | 36, each exactly once, with the canonical code (`app/geo.py`, scheme `psc-1`) |

## 2. Source

* **Dataset:** "India – State Boundaries" (`States/Admin2.shp/.shx/.dbf/.prj`) of the **DataMeet Community Maps
  Project**, https://github.com/datameet/maps, pinned at commit `b3fbbde595310b397a55d718e0958ce249a4fa1f`.
* **Lineage, as recorded in the repository history:**
  * 2015: an admin-level layer with Telangana was created from the Survey of India based state boundaries;
  * PR #50 (May 2020): "Updated the States & UT to status as per Jan 2020". This updated the Telangana / Andhra
    Pradesh boundary, created the Jammu & Kashmir and Ladakh UTs, and merged Dadra and Nagar Haveli and Daman
    and Diu;
  * PR #70 (Aug 2021): "Updated Ladhak & J&K boundary as per latest SOI Map";
  * PR #73 (Oct 2021): merged the two Ladakh features.
* **Pinned source checksums (SHA-256):** Admin2.shp `b61ebc11…130d`, Admin2.shx `dc428a44…016a`, Admin2.dbf
  `4ec2f9b8…cccd`, Admin2.prj `a02a27b1…07c4`. The full values are in the manifest and in
  `backend/tools/build_india_map.py`, and the build refuses files that do not match.

### Sources inspected and why they were not used

| Source | Finding |
|---|---|
| Survey of India outline maps (surveyofindia.gov.in/pages/outline-maps-of-india) | PDF / raster outline maps for printing. There is no state-level vector layer that a Flutter app could colour without manual digitising, which would be "hand-drawn geography" |
| onlinemaps.surveyofindia.gov.in | Requires an account. Stage 10 forbids creating external accounts |
| DataMeet "States" page (projects.datameet.org/maps/states) | An older, election-commission derived layer: pre-Telangana, pre-2019 UTs. **Outdated, rejected** |
| DataMeet `Survey-of-India-Index-Maps/StateBoundary` | A Survey of India download (indiamaps.gov.in) with 37 entries from before 2019 (separate DNH and DD, no Ladakh UT). **Outdated, rejected** |
| DataMeet `States/Admin2` | Current 36 regions; Survey of India based; J&K / Ladakh updated to the Survey of India map. **Used** |

## 3. Licence and permission to redistribute

* The DataMeet maps README (at the pinned commit) says: *"Unless explicitly stated, all datasets in this repository
  is shared under CC BY 4.0"*. `States/Admin2` carries no other licence statement. The repository's `LICENSE`
  file (MIT) covers the code and is also shipped.
* **CC BY 4.0** allows copying, redistribution and adaptation, including simplification, provided there is
  attribution, a link to the licence and an indication of changes. All three are in `ATTRIBUTION.txt`, the
  manifest and the map caption shown in the app.
* The project page of a *different*, older DataMeet layer mentions CC BY 2.5 India. That statement belongs to the
  rejected ECI-derived layer, not to `States/Admin2`.
* **Not claimed:** this is not a Survey of India product and not certified by it. The app labels it
  "Simplified display map for an academic prototype – not an official Survey of India map; boundaries are not
  authoritative at this scale".

## 4. Transformation (reproducible)

```powershell
# 1. download the four pinned Admin2 files from the commit above into a folder
# 2. install the free mapshaper tool (MPL-2.0) outside the project:   npm install mapshaper@0.6
backend\.venv\Scripts\python backend\tools\build_india_map.py --source <folder> --mapshaper "npx --prefix <tool dir> mapshaper"
```

Steps:
1. Verify the source checksums.
2. Simplify with mapshaper 0.6.121: `-simplify 2% keep-shapes planar -clean`. The simplification is
   topology-aware: shared borders are simplified once, so no gaps or overlaps appear between neighbours, and
   `keep-shapes` keeps small islands. mapshaper reported 111 small self-intersections it could not repair at
   this level. A rendered preview showed no visible artefact at state scale.
3. Round coordinates to 0.001° (about 110 m).
4. Attach canonical codes, failing unless exactly the 36 canonical regions appear.
5. Write the asset and the manifest.

## 5. Offline rendering

`frontend/lib/features/surveillance/india_map.dart` parses the asset with `rootBundle` and projects it
(equirectangular with cos 22° correction). It paints with a Flutter `CustomPainter` and hit-tests taps and hover
with `Path.contains`. There is no network access. Very small regions, such as Lakshadweep, are hard to tap, so
every region is also listed in the searchable region list next to the map.

Verified: the Flutter test loads the bundled file (36 regions, longitude inside 67–98°, manifest licence
CC BY 4.0). The backend unit test re-computes the asset SHA-256 against the manifest. In the Chrome
demonstration, the browser made no request to any map host (`docs/screenshots/stage10/`).
