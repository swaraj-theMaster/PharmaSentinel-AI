// FEFO (First Expired, First Out) stock selection – pure functions.
//
// Documented rules (docs/PROJECT_SPEC.md §11, STAGE_2_HANDOFF.md):
//  F1  Only cartons physically at the seller facility are considered.
//  F2  A carton is eligible only if it is `available`, full (never opened),
//      its batch is not expired at `now`, and it is not already part of an
//      active reservation or allocation.
//  F3  Eligible cartons are ranked by batch expiry (earliest first), then
//      batch ID, then carton ID – fully deterministic.
//  F4  Cartons are never split. Walking the ranked list, a carton is taken
//      while it fits completely inside the units still needed. The walk stops
//      at the first carton that does not fit (strict FEFO – a later-expiring
//      carton never jumps the queue). Nothing is rounded up, so the plan never
//      over-allocates.
//  F5  The result is full, partial or none. Partial plans need an explicit
//      reviewer confirmation; none means the request must be rejected.

import '../models/models.dart';

/// A carton at a facility together with its batch.
class StockCandidate {
  const StockCandidate(this.package, this.batch);
  final Package package;
  final Batch batch;
}

/// Why a carton cannot be offered, or null when it is eligible (rule F2).
ExclusionReason? exclusionFor(
  StockCandidate c, {
  required DateTime now,
  required Set<String> committedPackageIds,
}) {
  final p = c.package;
  if (p.state == PackageState.expired || c.batch.isExpiredAt(now)) {
    return ExclusionReason.expired;
  }
  if (p.state == PackageState.held) return ExclusionReason.held;
  if (p.state == PackageState.reserved) return ExclusionReason.reserved;
  if (committedPackageIds.contains(p.id)) return ExclusionReason.allocated;
  if (p.state != PackageState.available) return ExclusionReason.notAvailable;
  if (!p.isFull) return ExclusionReason.opened;
  return null;
}

/// Rule F3 ordering.
int fefoCompare(StockCandidate a, StockCandidate b) {
  final e = a.batch.expiresAt.compareTo(b.batch.expiresAt);
  if (e != 0) return e;
  final bt = a.batch.id.compareTo(b.batch.id);
  if (bt != 0) return bt;
  return a.package.id.compareTo(b.package.id);
}

class FefoSelection {
  const FefoSelection({
    required this.selected,
    required this.eligible,
    required this.excluded,
  });

  /// Cartons chosen for the requested quantity, FEFO order.
  final List<StockCandidate> selected;

  /// Every eligible carton, FEFO order.
  final List<StockCandidate> eligible;
  final List<(StockCandidate, ExclusionReason)> excluded;

  int get selectedUnits =>
      selected.fold(0, (s, c) => s + c.package.remainingUnits);
  int get eligibleUnits =>
      eligible.fold(0, (s, c) => s + c.package.remainingUnits);
}

/// Applies rules F2–F4 to the cartons of one product at one facility.
FefoSelection selectFefo({
  required List<StockCandidate> candidates,
  required int requestedUnits,
  required DateTime now,
  Set<String> committedPackageIds = const {},
}) {
  final eligible = <StockCandidate>[];
  final excluded = <(StockCandidate, ExclusionReason)>[];
  for (final c in candidates) {
    final reason = exclusionFor(
      c,
      now: now,
      committedPackageIds: committedPackageIds,
    );
    if (reason == null) {
      eligible.add(c);
    } else {
      excluded.add((c, reason));
    }
  }
  eligible.sort(fefoCompare);
  excluded.sort((a, b) => fefoCompare(a.$1, b.$1));

  final selected = <StockCandidate>[];
  var remaining = requestedUnits;
  for (final c in eligible) {
    if (remaining <= 0) break;
    final units = c.package.remainingUnits;
    if (units > remaining) break; // F4: strict FEFO, never split or round up.
    selected.add(c);
    remaining -= units;
  }
  return FefoSelection(
    selected: selected,
    eligible: eligible,
    excluded: excluded,
  );
}

/// Whole-carton quantities around [requestedUnits] for a buyer (rule F4):
/// the largest FEFO prefix total ≤ requested and the next one above it.
({int lowerUnits, int lowerCartons, int? higherUnits, int? higherCartons})
wholeCartonOptions(List<StockCandidate> eligibleFefoOrder, int requestedUnits) {
  var total = 0;
  var count = 0;
  for (final c in eligibleFefoOrder) {
    final next = total + c.package.remainingUnits;
    if (next > requestedUnits) {
      return (
        lowerUnits: total,
        lowerCartons: count,
        higherUnits: next,
        higherCartons: count + 1,
      );
    }
    total = next;
    count++;
  }
  return (
    lowerUnits: total,
    lowerCartons: count,
    higherUnits: null,
    higherCartons: null,
  );
}
