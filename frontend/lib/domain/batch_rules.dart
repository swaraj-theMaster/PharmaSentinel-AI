// Batch creation rules – pure functions shared by the form (instant feedback)
// and the repository (authoritative check). The repository always re-checks.

import '../models/models.dart';

abstract final class BatchLimits {
  static const maxUnits = 100000;
  static const maxCartons = 60;
  static const minBatchNumberLength = 3;
  static const maxBatchNumberLength = 30;
}

/// Upper-case, trimmed batch number used for comparison and storage.
String normalizeBatchNumber(String value) => value.trim().toUpperCase();

String? batchNumberError(String value) {
  final v = normalizeBatchNumber(value);
  if (v.isEmpty) return 'Enter the batch number printed on the packs.';
  if (v.length < BatchLimits.minBatchNumberLength ||
      v.length > BatchLimits.maxBatchNumberLength) {
    return 'Use ${BatchLimits.minBatchNumberLength}–${BatchLimits.maxBatchNumberLength} characters.';
  }
  if (!RegExp(r'^[A-Z0-9][A-Z0-9\-/]*$').hasMatch(v)) {
    return 'Use letters, numbers, "-" or "/" only (for example TRM-2611-D).';
  }
  return null;
}

/// Even split of [totalUnits] over [cartons]: every carton gets the same
/// amount and the first `total % cartons` cartons get one extra unit.
/// Deterministic, and the parts always sum exactly to [totalUnits].
List<int> splitEvenly(int totalUnits, int cartons) {
  if (cartons <= 0 || totalUnits <= 0) return const [];
  final base = totalUnits ~/ cartons;
  final extra = totalUnits % cartons;
  return [for (var i = 0; i < cartons; i++) base + (i < extra ? 1 : 0)];
}

DateTime dateOnly(DateTime d) {
  final u = d.toUtc();
  return DateTime.utc(u.year, u.month, u.day);
}

/// All field errors for a batch request (empty map = valid). Duplicate batch
/// numbers and product ownership are checked by the repository because they
/// need stored data.
Map<String, String> validateBatchFields({
  required Product? product,
  required String batchNumber,
  required DateTime? manufacturedOn,
  required DateTime? expiresOn,
  required int? totalUnits,
  required List<int> cartonUnits,
  required DateTime today,
}) {
  final errors = <String, String>{};
  if (product == null) errors['productId'] = 'Choose a product.';
  final bn = batchNumberError(batchNumber);
  if (bn != null) errors['batchNumber'] = bn;

  final day = dateOnly(today);
  if (manufacturedOn == null) {
    errors['manufacturedOn'] = 'Choose the manufacturing date.';
  } else if (dateOnly(manufacturedOn).isAfter(day)) {
    errors['manufacturedOn'] =
        'The manufacturing date cannot be in the future.';
  }
  if (expiresOn == null) {
    errors['expiresOn'] = 'Choose the expiry date.';
  } else if (manufacturedOn != null) {
    final mfg = dateOnly(manufacturedOn);
    final exp = dateOnly(expiresOn);
    if (!exp.isAfter(mfg)) {
      errors['expiresOn'] =
          'The expiry date must be after the manufacturing date.';
    } else if (!exp.isAfter(day)) {
      errors['expiresOn'] = 'This batch would already be expired.';
    } else if (product != null &&
        exp.difference(mfg).inDays > product.shelfLifeDays) {
      errors['expiresOn'] =
          'Expiry is longer than the product shelf life (${product.shelfLifeDays} days).';
    }
  }

  if (totalUnits == null) {
    errors['totalUnits'] = 'Enter the total number of units.';
  } else if (totalUnits <= 0) {
    errors['totalUnits'] = 'The quantity must be greater than zero.';
  } else if (totalUnits > BatchLimits.maxUnits) {
    errors['totalUnits'] = 'Demo limit: at most ${BatchLimits.maxUnits} units.';
  }

  if (cartonUnits.isEmpty) {
    errors['cartonUnits'] = 'Add at least one carton.';
  } else if (cartonUnits.length > BatchLimits.maxCartons) {
    errors['cartonUnits'] =
        'Demo limit: at most ${BatchLimits.maxCartons} cartons per batch.';
  } else if (cartonUnits.any((u) => u <= 0)) {
    errors['cartonUnits'] = 'Every carton must contain at least one unit.';
  } else if (totalUnits != null && totalUnits > 0) {
    final sum = cartonUnits.fold(0, (s, u) => s + u);
    if (sum != totalUnits) {
      errors['cartonUnits'] =
          'Carton quantities add up to $sum units, but the batch has $totalUnits. They must match exactly.';
    }
  }
  return errors;
}
