import 'package:flutter/material.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/demo_clock.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/status_chip.dart';
import 'module_scaffold.dart';

/// Inventory derived from cartons, FEFO ordered (earliest expiry first).
class InventoryView extends StatelessWidget {
  const InventoryView({
    super.key,
    required this.module,
    this.extra = const [],
    this.operationalNote,
  });

  /// Stage 7: shown instead of the read-only preview notice where the view is operational.
  final String? operationalNote;
  final NavModule module;

  /// Stage 7: the carton-level list (search, filters, traceability) under the totals.
  final List<Widget> extra;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      operationalNote: operationalNote,
      children: [
        WithData<List<InventoryLine>>(
          provider: inventoryProvider,
          emptyTitle: 'No stock on hand',
          emptyMessage: 'Stock appears here after you confirm a receipt.',
          builder: (lines, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Padding(
                padding: EdgeInsets.only(bottom: Gap.sm),
                child: Text(
                  'Sorted FEFO – first expiry, first out.',
                  style: TextStyle(color: AppColors.textMuted),
                ),
              ),
              for (final (i, l) in lines.indexed)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: InventoryTile(line: l, refs: refs, fefoRank: i + 1),
                ),
            ],
          ),
        ),
        for (final w in extra)
          Padding(
            padding: const EdgeInsets.only(top: Gap.md),
            child: w,
          ),
      ],
    );
  }
}

class InventoryTile extends StatelessWidget {
  const InventoryTile({
    super.key,
    required this.line,
    required this.refs,
    this.fefoRank,
  });
  final InventoryLine line;
  final ReferenceData refs;
  final int? fefoRank;

  @override
  Widget build(BuildContext context) {
    final nearExpiry =
        line.batch.expiresAt.difference(DemoClock.now).inDays < 90;
    return RecordTile(
      leading: LeadingIcon(
        Icons.inventory_outlined,
        color: nearExpiry ? AppColors.warning : AppColors.teal,
      ),
      title: '${line.product.name} · ${line.batch.id}',
      subtitle:
          '${formatCount(line.availableUnits)} available · ${formatCount(line.reservedUnits)} reserved · ${line.cartons} cartons',
      lines: [
        'Expires ${formatDate(line.batch.expiresAt)} · ${refs.facilityName(line.facilityId)}',
        if (line.heldUnits + line.expiredUnits > 0)
          '${line.heldUnits} held · ${line.expiredUnits} expired',
      ],
      trailing: Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        children: [
          if (fefoRank != null)
            StatusChip('FEFO #$fefoRank', tone: Tone.brand, icon: Icons.sort),
          if (nearExpiry) const StatusChip('Near expiry', tone: Tone.warning),
        ],
      ),
    );
  }
}

/// Product catalogue (manufacturer products; distributor/pharmacy catalogue).
class ProductsView extends StatelessWidget {
  const ProductsView({super.key, required this.module, this.canEdit = false});
  final NavModule module;
  final bool canEdit;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      actions: [
        if (canEdit)
          FilledButton.icon(
            onPressed: () => showFutureFeatureDialog(
              context,
              feature: 'Adding a product',
              stage: 0,
            ),
            icon: const Icon(Icons.add),
            label: const Text('Add product'),
          ),
      ],
      children: [
        WithData<ReferenceData>(
          provider: referenceDataProvider,
          builder: (refs, _) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final p in refs.products.values)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: RecordTile(
                    leading: const LeadingIcon(Icons.medication_outlined),
                    title: '${p.name} (${p.id})',
                    subtitle: '${p.category} · ${p.form} · ${p.strength}',
                    lines: [
                      'Shelf life ${p.shelfLifeDays} days · Storage: ${refs.storageProfiles[p.storageProfileId]?.label}',
                      'Made by ${refs.orgName(p.manufacturerId)}',
                    ],
                    trailing: p.prescriptionRequired
                        ? const StatusChip(
                            'Prescription required',
                            tone: Tone.warning,
                            icon: Icons.description_outlined,
                          )
                        : null,
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

/// Simulated sensor readings compared with storage profile limits.
class SensorsView extends StatelessWidget {
  const SensorsView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      previewNote:
          'Static simulated readings – no hardware is connected. Live virtual sensors '
          'with history charts are planned for ${stageLabel(6)}.',
      children: [
        WithData<List<SensorView>>(
          provider: sensorsProvider,
          emptyTitle: 'No sensors',
          emptyMessage: 'No simulated devices are linked to your facilities.',
          builder: (list, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final s in list)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: SensorTile(view: s),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class SensorTile extends StatelessWidget {
  const SensorTile({super.key, required this.view});
  final SensorView view;

  @override
  Widget build(BuildContext context) {
    final r = view.reading;
    final p = view.profile;
    return RecordTile(
      leading: LeadingIcon(
        Icons.thermostat_outlined,
        color: toneForSensor(view.health).color,
      ),
      title: '${r.label} (${r.deviceId})',
      subtitle:
          '${r.temperatureC.toStringAsFixed(1)} °C · ${r.humidityPct.toStringAsFixed(0)} % RH',
      lines: [
        'Limits: ${p.minTempC.toStringAsFixed(0)}–${p.maxTempC.toStringAsFixed(0)} °C, '
            '${p.minHumidityPct.toStringAsFixed(0)}–${p.maxHumidityPct.toStringAsFixed(0)} % RH (illustrative)',
        'Last heartbeat ${formatRelative(r.heartbeatAt)}',
      ],
      trailing: StatusChip(
        labelForSensor(view.health),
        tone: toneForSensor(view.health),
      ),
    );
  }
}
