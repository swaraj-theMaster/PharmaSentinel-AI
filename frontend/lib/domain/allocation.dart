// FIFO truck allocation – pure functions (blueprint §07).
//
// Documented rules:
//  A1  Acceptances are processed one at a time in the order they arrive
//      (first committed acceptance wins). The mock repository applies each
//      acceptance in a single synchronous update, so no two can interleave.
//  A2  allocatedCartons = min(available truck capacity, remaining cartons).
//  A3  Cartons are handed out in the request's stored FEFO order; a carton
//      already in any open allocation is never handed out again.
//  A4  remainingCartons decreases by the allocated amount; the request is
//      `partially_allocated` while cartons remain and `filled` at zero, after
//      which further acceptances are rejected (`request_closed`).
//  A5  One open allocation per driver and per truck.

import 'dart:math' as math;

/// Rule A2.
int allocationSize({required int truckCapacity, required int remaining}) =>
    math.max(0, math.min(truckCapacity, remaining));

/// Rule A3: the next [count] cartons of [pool] not in [alreadyAllocated].
List<String> nextCartons({
  required List<String> pool,
  required Set<String> alreadyAllocated,
  required int count,
}) {
  final out = <String>[];
  for (final id in pool) {
    if (out.length == count) break;
    if (!alreadyAllocated.contains(id)) out.add(id);
  }
  return out;
}

/// Replays a sequence of acceptances against one request. Used by tests and
/// the documentation to show the expected outcome of a scenario, e.g.
/// 100 cartons and six 20-carton trucks → [20, 20, 20, 20, 20, 0].
List<int> simulateFifo({
  required int totalCartons,
  required List<int> truckCapacities,
}) {
  var remaining = totalCartons;
  return [
    for (final cap in truckCapacities)
      () {
        final n = allocationSize(truckCapacity: cap, remaining: remaining);
        remaining -= n;
        return n;
      }(),
  ];
}
