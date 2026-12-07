import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/simulation_repository.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';
import '../modules/stock_views.dart';
import 'journey_live_screen.dart';
import 'live_poller.dart';
import 'road_map.dart';
import 'sensor_widgets.dart';

/// First path segment of the current page (= role portal), e.g. "regulator".
String currentPortal(BuildContext context) {
  final segs = GoRouterState.of(context).uri.pathSegments;
  return segs.isEmpty ? '' : segs.first;
}

String trackingPath(BuildContext context, String journeyId) {
  final portal = currentPortal(context);
  final from = Uri.encodeComponent(GoRouterState.of(context).uri.path);
  return portal == 'driver'
      ? '/driver/simulation/$journeyId?from=$from'
      : '/$portal/tracking/$journeyId?from=$from';
}

/// Live simulated journeys visible to the signed-in user (server-scoped).
/// [onlyShipments] narrows the list to the shipments shown on the page.
/// [showMap] adds one map with every truck (regulator monitor).
class LiveJourneysCard extends ConsumerStatefulWidget {
  const LiveJourneysCard({super.key, this.onlyShipments, this.showMap = false});
  final Set<String>? onlyShipments;
  final bool showMap;

  @override
  ConsumerState<LiveJourneysCard> createState() => _LiveJourneysCardState();
}

class _LiveJourneysCardState extends ConsumerState<LiveJourneysCard> {
  LivePoller<List<SimJourneySummary>>? _poller;
  RoadNetwork? _network;

  @override
  void initState() {
    super.initState();
    final repo = ref.read(simulationRepositoryProvider);
    if (!repo.supported) return;
    _poller =
        LivePoller<List<SimJourneySummary>>(
          fetch: repo.journeys,
          // a list may lose a journey (it finished), so every answer is accepted;
          // the per-journey sequence check happens on the single-journey screen.
          sequenceOf: (_) => 0,
          interval: Duration(seconds: widget.showMap ? 1 : 2),
          staleAfter: const Duration(seconds: 6),
        )..addListener(() {
          if (mounted) setState(() {});
        });
    _poller!.start();
    if (widget.showMap) {
      unawaited(
        repo.network().then((n) {
          if (mounted) setState(() => _network = n);
        }, onError: (_) {}),
      );
    }
  }

  @override
  void dispose() {
    _poller?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = _poller;
    if (p == null) return const SizedBox.shrink();
    final all = p.value;
    if (all == null) {
      return p.lastError != null
          ? MessageBox(
              tone: Tone.warning,
              title: 'Live tracking unavailable',
              message: '${p.lastError}',
            )
          : const LoadingView(message: 'Loading live journeys…');
    }
    final list = [
      for (final j in all)
        if (!j.legacy &&
            (widget.onlyShipments == null ||
                widget.onlyShipments!.contains(j.shipment.id)))
          j,
    ];
    final refs = ref.watch(referenceDataProvider).value;
    final names = {
      for (final f in refs?.facilities.values ?? const <Facility>[])
        f.id: f.name,
    };
    final stale = p.isStale;
    return Padding(
      padding: const EdgeInsets.only(bottom: Gap.lg),
      child: Card(
        key: const Key('live-journeys'),
        child: Padding(
          padding: const EdgeInsets.all(Gap.lg),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  const Icon(Icons.local_shipping, color: AppColors.teal),
                  const SizedBox(width: Gap.xs),
                  Expanded(
                    child: Text(
                      'Live trucks (simulated)',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                  Icon(
                    Icons.circle,
                    size: 10,
                    color: stale ? AppColors.danger : AppColors.success,
                  ),
                  const SizedBox(width: Gap.xs),
                  Text(
                    stale ? 'Connection lost – not current' : 'Live',
                    style: const TextStyle(
                      fontSize: 12,
                      color: AppColors.textMuted,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: Gap.sm),
              if (list.isEmpty)
                const Text(
                  'No truck is on the road for these shipments right now.',
                  style: TextStyle(color: AppColors.textMuted),
                )
              else ...[
                if (widget.showMap && _network != null)
                  Card(
                    clipBehavior: Clip.antiAlias,
                    margin: const EdgeInsets.only(bottom: Gap.md),
                    child: SizedBox(
                      height: context.screenSize == ScreenSize.compact
                          ? 280
                          : 420,
                      child: RoadMap(
                        key: const Key('monitor-map'),
                        network: _network!,
                        facilityNames: names,
                        stale: stale,
                        trucks: [
                          for (final j in list)
                            if (j.live != null)
                              MapTruck(
                                live: j.live!,
                                label: j.truck?.registrationNo ?? j.journey.id,
                              ),
                        ],
                      ),
                    ),
                  ),
                for (final j in list) _LiveRow(summary: j, stale: stale),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _LiveRow extends StatelessWidget {
  const _LiveRow({required this.summary, required this.stale});
  final SimJourneySummary summary;
  final bool stale;

  @override
  Widget build(BuildContext context) {
    final l = summary.live;
    final status = l?.status ?? summary.journey.status;
    return ListTile(
      key: Key('live-row-${summary.journey.id}'),
      contentPadding: EdgeInsets.zero,
      leading: Icon(
        l?.offRoute == true ? Icons.alt_route : Icons.local_shipping_outlined,
        color: l?.offRoute == true ? AppColors.warning : AppColors.teal,
      ),
      title: Text(
        '${summary.journey.id} · ${summary.truck?.registrationNo ?? '–'} · ${summary.source.name} → ${summary.destination.name}',
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: Text(
        l == null
            ? 'No live data yet'
            : '${status.label} · ${l.progressPct.toStringAsFixed(0)} % · '
                  '${stale ? '–' : l.speedKph.toStringAsFixed(0)} km/h'
                  '${l.offRoute ? ' · OFF ROUTE' : ''} · driver ${summary.driver?.displayName ?? '–'}',
      ),
      trailing: Wrap(
        spacing: Gap.xs,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          StatusChip(status.label, tone: toneForJourney(status)),
          FilledButton.tonal(
            key: Key('track-${summary.journey.id}'),
            onPressed: () =>
                context.go(trackingPath(context, summary.journey.id)),
            child: Text(currentPortal(context) == 'driver' ? 'Drive' : 'Track'),
          ),
        ],
      ),
    );
  }
}

/// Live virtual sensors (warehouse: own facilities + trucks it sends;
/// regulator: all). Mock mode keeps the Stage 1 static preview and says why.
class LiveSensorsView extends ConsumerStatefulWidget {
  const LiveSensorsView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<LiveSensorsView> createState() => _LiveSensorsViewState();
}

class _LiveSensorsViewState extends ConsumerState<LiveSensorsView> {
  LivePoller<List<VirtualSensor>>? _poller;

  @override
  void initState() {
    super.initState();
    final repo = ref.read(simulationRepositoryProvider);
    if (!repo.supported) return;
    _poller =
        LivePoller<List<VirtualSensor>>(
            fetch: repo.sensors,
            sequenceOf: (_) => 0,
            interval: const Duration(seconds: 5),
            staleAfter: const Duration(seconds: 15),
          )
          ..addListener(() {
            if (mounted) setState(() {});
          })
          ..start();
  }

  @override
  void dispose() {
    _poller?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = _poller;
    if (p == null) return SensorsView(module: widget.module);
    final list = p.value;
    final excursions = list?.where((s) => s.health == 'excursion').length ?? 0;
    final silent = list?.where((s) => s.health == 'stale').length ?? 0;
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Working demo: software-generated (virtual) sensors – no hardware is connected. A new reading '
          'every 5 s; an alert is raised after 3 readings in a row outside the product limits, and a device '
          'that sends nothing for 30 s is shown as "Not reporting".',
      children: [
        if (p.isStale)
          const Padding(
            padding: EdgeInsets.only(bottom: Gap.sm),
            child: MessageBox(
              tone: Tone.danger,
              title: 'Connection lost',
              message: 'The values below are the last ones received and are NOT current.',
            ),
          ),
        if (list == null)
          p.lastError != null
              ? ErrorView(error: p.lastError!, onRetry: p.poll)
              : const LoadingView()
        else if (list.isEmpty)
          const EmptyView(
            title: 'No sensors',
            message: 'No virtual devices are linked to what you can see.',
          )
        else ...[
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.xs,
            children: [
              StatusChip('${list.length} devices', tone: Tone.info),
              StatusChip(
                '$excursions outside limits',
                tone: excursions > 0 ? Tone.danger : Tone.success,
              ),
              StatusChip(
                '$silent not reporting',
                tone: silent > 0 ? Tone.warning : Tone.success,
              ),
            ],
          ),
          const SizedBox(height: Gap.md),
          for (final s in list) SensorCard(sensor: s, onChanged: p.poll),
        ],
      ],
    );
  }
}
