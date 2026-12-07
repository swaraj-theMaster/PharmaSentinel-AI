import 'package:flutter/material.dart';

import '../../core/tokens.dart';
import '../../models/models.dart';

/// Status shown as icon + text + colour (never colour alone).
class StatusChip extends StatelessWidget {
  const StatusChip(
    this.label, {
    super.key,
    this.tone = Tone.neutral,
    this.icon,
  });

  final String label;
  final Tone tone;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: tone.color.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: tone.color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon ?? tone.icon, size: 14, color: tone.color),
          const SizedBox(width: 4),
          Flexible(
            child: Text(
              label,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: Color.lerp(tone.color, Colors.black, 0.25),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

// ---- Status → tone mapping (UI concern, kept in one place) ----

Tone toneForSeverity(AlertSeverity s) => switch (s) {
  AlertSeverity.low => Tone.info,
  AlertSeverity.medium => Tone.warning,
  AlertSeverity.high => Tone.danger,
  AlertSeverity.critical => Tone.danger,
};

Tone toneForAlertStatus(AlertStatus s) => switch (s) {
  AlertStatus.open || AlertStatus.reopened => Tone.warning,
  AlertStatus.acknowledged || AlertStatus.investigating => Tone.info,
  AlertStatus.resolved => Tone.success,
};

Tone toneForShipment(ShipmentStatus s) => switch (s) {
  ShipmentStatus.received => Tone.success,
  ShipmentStatus.disputed || ShipmentStatus.cancelled => Tone.danger,
  ShipmentStatus.partiallyReceived => Tone.warning,
  _ => Tone.info,
};

Tone toneForOrder(OrderStatus s) => switch (s) {
  OrderStatus.completed => Tone.success,
  OrderStatus.rejected || OrderStatus.cancelled => Tone.danger,
  OrderStatus.pending => Tone.warning,
  _ => Tone.info,
};

Tone toneForDocument(DocumentStatus s) => switch (s) {
  DocumentStatus.verified => Tone.success,
  DocumentStatus.rejected || DocumentStatus.expired => Tone.danger,
  DocumentStatus.underReview || DocumentStatus.processing => Tone.info,
  DocumentStatus.submitted => Tone.neutral,
};

Tone toneForBatch(BatchStatus s) => switch (s) {
  BatchStatus.created => Tone.warning,
  BatchStatus.dispatched => Tone.info,
  BatchStatus.atWarehouse => Tone.success,
  BatchStatus.inDistribution => Tone.brand,
};

Tone toneForTransportRequest(TransportRequestStatus s) => switch (s) {
  TransportRequestStatus.open => Tone.warning,
  TransportRequestStatus.partiallyAllocated => Tone.warning,
  TransportRequestStatus.filled => Tone.success,
  TransportRequestStatus.cancelled => Tone.neutral,
};

Tone toneForSensor(SensorHealth h) => switch (h) {
  SensorHealth.normal => Tone.success,
  SensorHealth.excursion => Tone.danger,
  SensorHealth.stale => Tone.warning,
};

String labelForSensor(SensorHealth h) => switch (h) {
  SensorHealth.normal => 'Within limits',
  SensorHealth.excursion => 'Outside limits',
  SensorHealth.stale => 'Stale – no recent reading',
};
