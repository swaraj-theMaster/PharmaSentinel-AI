# Simulation architecture (Stage 6)

How the live truck simulation and the virtual IoT sensors work. Everything is
**local, synthetic and software-generated**. There is no GPS, no real map
service, no routing API, no hardware and no real location data.

## 1. One engine, many viewers

```
 driver screen ──commands──▶ FastAPI ──▶ SimulationEngine (one per backend process)
                                              │  ticks once per second
                                              ├─▶ RTDB  /journeys/{id}/live   (every tick, with a sequence number)
                                              ├─▶ RTDB  /telemetry/{device}   (every 5 s)
                                              └─▶ Firestore                   (checkpoint every 10 s + milestones)
 observer screens ◀── GET /simulation/... every ~1 s (scoped by role, through FastAPI) ◀──┘
```

* **The server owns the state.** The Flutter app never moves a truck. It sends
  driver *commands* and shows the state it receives. Between two server updates
  the map animates the truck along the line it has already been confirmed to
  travel (visual smoothing only; nothing is invented).
* **One owner.** `get_engine()` returns one engine per backend process. A
  Firestore lease (`system/sim_engine`, renewed every tick, expires after 15 s)
  stops a second backend process from driving the same journeys at the same time.
* **Serialised per journey.** Each journey has its own lock. A tick and a
  command for the same journey never run at the same time; different journeys
  are independent of each other.
* **Injectable clocks.** The engine takes a wall clock (timestamps) and a
  monotonic clock (elapsed time). Tests use a fake monotonic clock and call
  `engine.tick(t)` themselves, so nothing depends on real waiting.
* **Start/stop.** The backend starts the engine thread at startup and stops it
  at shutdown (final checkpoint, lease released). Set
  `PHARMA_SIM_AUTOSTART=0` to disable autostart (all tests do this).

## 2. Fictional road network (`backend/app/sim/network.py`)

* A 4 × 6 grid of junctions `J-A1 … J-D6` (rows A–D south→north, columns 1–6
  west→east, 1.6 km apart). Three links are removed and three diagonals are
  added, so there are real alternatives and dead-end-free detours.
* Facility nodes (`F-W01`, `F-D01`, `F-D02`, `F-P01`, `F-P02`, `F-M01`,
  `F-M02`) hang off a junction each. Unknown facilities get a stable
  hash-based junction.
* Version `fictional-net-v1`. Routes are computed with Dijkstra and **stored on
  the journey** (`route`, `routeId = RTE-{journeyId}`), so the same route is shown
  after a refresh or a restart. Stage 7 reuses the same network and routes.
* Example: Bhiwandi warehouse → Bengaluru depot = `F-W01, J-B1 … J-B6, J-C6, F-D01`,
  12.2 km.

## 3. Motion and commands (`backend/app/sim/motion.py`, pure functions)

| Item | Rule |
|---|---|
| States | `ready → moving ⇄ paused → arrived` (`completed`/`disputed` exist for Stage 7) |
| Speed | 10–80 km/h, steps of 10, default 40 |
| Time multiplier | 1×, 2×, 5×, 10×, 20×: makes *simulated time* run faster. It does **not** change the vehicle speed. |
| Turning | At the next junction only: `turn_left` / `turn_right` / `go_straight` (25° threshold, no U-turns). No teleporting. |
| Off route | Leaving the planned route sets `offRoute`. Progress is **frozen** while off route; the truck is guided back by the shortest path. |
| Progress | Planned distance done ÷ planned total. 100 % **only** at the confirmed destination. |
| Validation | Every command is checked: `invalid_transition`, `journey_arrived`, `speed_out_of_range`, `turn_unavailable`, `no_junction`, `validation_failed`. |
| Max step | One tick advances at most 5 s of real time (protects against a stalled thread jumping the truck). |

## 4. Storage

| Where | What | How often |
|---|---|---|
| RTDB `/journeys/{id}/live` | full live state + increasing `sequence` | every tick |
| Firestore `journeys/{id}` | `route`, `simulatorVersion`, `sim` map (position, speed, progress…), `sequence` | checkpoint every 10 s, and on every command / milestone |
| Firestore `journey_events` (`JEV-nnnn`) | route assigned, commands, deviation start/end, delay, issue, recovered after restart, controller timeout, arrived | per event (not per tick) |
| RTDB `/telemetry/{device}` | latest reading + bounded history (120 samples) | every 5 s |
| Firestore `iot_devices/{id}` | latest reading, health, scenario | every 5 s |
| Firestore `sensor_events` (`SEV-nnnn`) | excursion started/ended, offline/online, scenario changes | per event |

Safety rules:

* **Stale snapshots are ignored.** Loading prefers the RTDB live state when its
  sequence is higher than Firestore's. A checkpoint never overwrites a stored
  journey whose sequence is already higher. The Stage 5 snapshot sync also skips
  when RTDB is newer.
* **Persistence failure stops the truck safely.** If the RTDB write fails, the
  step is undone (the truck does not "move in memory only") and a `fault` is set
  and shown on screen.
* **Idempotent commands.** Every command carries a `clientRequestId`. The same ID
  returns the stored answer (`replayed: true`); the same ID with a different
  command is rejected (`idempotency_conflict`).
* **Arrival happens once.** A unique key `arrival__{journeyId}` guarantees one
  arrival audit record and one set of notifications.

## 5. Restart and disconnect policy

* **Backend restart:** a journey that was `moving` is loaded as **`paused`**,
  with a `recovered_after_restart` event. Downtime is never "driven through".
  The driver presses Resume.
* **Driver screen closed (controller disconnect):** the driver's own polling of
  `/live` is the heartbeat. After **60 s** without it, a moving truck is paused
  (`controller_timeout` event). Observers do not count as a heartbeat.
* **`scripts\stop-all.ps1`:** stops the backend **first** (the simulation stops
  writing), then saves and verifies the emulator data (records, logins,
  document checksums), then stops the emulators. If the save fails, the
  emulators keep running and the script says how to restart the backend.

## 6. Rule-based surveillance alerts

| Alert (category) | Rule | De-duplication |
|---|---|---|
| Route deviation (`route_deviation`) | the truck enters a segment that is not on the planned route | one alert per deviation *episode* (`route_deviation:{journey}:{episode}`); the alert records `conditionEndedAt` when the truck is back on route, but stays open for a human to review |
| Delay (`delay`) | simulated time > 1.5 × (planned km at 40 km/h) + 5 min while moving | once per journey |
| Storage excursion (`storage`) | 3 readings in a row outside the product limits | one per episode (`sensor:{device}:{kind}:{episode}`); ends after 3 readings back inside |
| Device offline (`device`) | no reading for 30 s | one per episode |
| Driver issue | driver presses "Report a problem" | idempotent per request ID |

Deviation, delay and storage/device alerts are marked `ruleBased: true`. None of them are AI. Alerts go to the regulator, the
sending and receiving organisations and the driver, as relevant.

## 7. Virtual sensors (`backend/app/sim/sensors.py`)

* Each simulated truck gets a device `DEV-{journeyId}`. Its limits are the
  **strictest intersection** of the storage profiles of every product on board.
  Facility devices come from the seeded `iot_devices`.
* A new reading every 5 s. Each reading moves 35 % of the way towards a target
  plus a small **deterministic** wobble (a hash of device and sample number), so
  values change gradually and tests are repeatable.
* Synthetic scenarios (test controls, clearly labelled): `normal`,
  `temperature_excursion` (target = max + 4 °C), `humidity_excursion`
  (target = max + 12 % RH), `disconnect` (no readings → stale after 30 s).
  Choosing `normal` again is the recovery.
* Who may set a scenario: regulator (any device); an organisation (its own
  facility devices); the driver (their own truck's device).

## 8. Who sees what

| Role | Live journeys | Controls |
|---|---|---|
| Driver | own journey | yes (only the assigned driver) |
| Manufacturer | journeys carrying its products | no |
| Warehouse | outgoing journeys | no |
| Distributor | incoming journeys | no |
| Regulator | all (monitor map) | no (read-only) |
| Pharmacy | none unrelated (404) | no |

Firebase security rules are unchanged: browsers have no direct access to
Firestore/RTDB; all live data goes through FastAPI with the same scoping
(`pickup.can_view`).

## 9. Legacy journeys

Journeys seeded in Stage 1 (e.g. `JRN-01`) have no `simulated` flag. They are
**not reinterpreted**: no route is assigned, they cannot be controlled, and the
API returns them with a note ("Illustrative Stage 1 snapshot – this older
journey is not simulated live"). Only journeys created by a Stage 5 pickup are
simulated.

## 10. Stage 7 – delivery completion

* `POST /deliveries/{id}/confirm` takes the journey's lock (`engine.lock_for`) so no tick or
  command of that journey runs while the receipt commits. The Firestore transaction sets the
  journey `completed` (sequence above both the stored and the in-memory sequence),
  `trackingActive: false`, speed 0, and archives the truck sensor.
* Afterwards `engine.complete_journey` aligns the memory copy, stops sampling the device and
  `engine.sync_final` writes the final state to RTDB unless RTDB already has the same or a
  newer completed state. Failure → `realtimeSync: "pending"`, repaired by
  `POST /journeys/{id}/sync-final` (never repeats the custody transfer).
* Guards (`TERMINAL = ("completed",)`): `_persist_doc` and `_checkpoint` never overwrite a
  completed journey; `entry()` ignores a stale RTDB copy of a completed journey and does not
  recover or restart it; commands are refused; the driver screen shows "Delivered".
* The route, travelled distance, arrival time, events and sensor history are kept; a released
  truck can take the next transport request.


## 11. Stage 8 – arrival evidence

The arrival milestone (written once per journey in the engine's checkpoint transaction) now also
writes an `ARRIVAL` ledger event in the same transaction. GPS ticks and sensor readings are never
anchored. During `stop-all` the engine is stopped through `/internal/quiesce` before saving.
