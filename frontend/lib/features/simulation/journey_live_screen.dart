import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/simulation_repository.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import 'live_poller.dart';
import 'road_map.dart';
import 'sensor_widgets.dart';
import '../ledger/ledger_views.dart';

const arrivalMessage =
    'Truck arrived — waiting for the receiver to scan and confirm the delivery.';
const completedMessage =
    'Delivery completed — the receiver scanned and confirmed the cartons. The truck is released.';

Tone toneForJourney(JourneyStatus s) => switch (s) {
  JourneyStatus.moving => Tone.success,
  JourneyStatus.paused => Tone.warning,
  JourneyStatus.arrived || JourneyStatus.completed => Tone.brand,
  JourneyStatus.disputed => Tone.danger,
  JourneyStatus.ready => Tone.info,
};

/// Live simulation of one journey. The assigned driver gets the controls;
/// everyone else allowed to see the journey watches the same server state.
class JourneyLiveScreen extends ConsumerStatefulWidget {
  const JourneyLiveScreen({
    super.key,
    required this.journeyId,
    required this.backPath,
    required this.backLabel,
  });
  final String journeyId;
  final String backPath;
  final String backLabel;

  @override
  ConsumerState<JourneyLiveScreen> createState() => _JourneyLiveScreenState();
}

class _JourneyLiveScreenState extends ConsumerState<JourneyLiveScreen> {
  RoadNetwork? _network;
  SimJourneyDetail? _detail;
  Object? _loadError;
  LivePoller<LiveJourney>? _poller;
  Timer? _slow;
  bool _busy = false;
  String? _message;
  Tone _messageTone = Tone.info;

  SimulationRepository get _repo => ref.read(simulationRepositoryProvider);

  @override
  void initState() {
    super.initState();
    if (ref.read(simulationRepositoryProvider).supported) _load();
  }

  Future<void> _load() async {
    try {
      final net = await _repo.network();
      final d = await _repo.journey(widget.journeyId);
      if (!mounted) return;
      setState(() {
        _network = net;
        _detail = d;
      });
      if (d != null && !d.summary.legacy) {
        _poller =
            LivePoller<LiveJourney>(
                fetch: () => _repo.live(widget.journeyId),
                sequenceOf: (l) => l.sequence,
              )
              ..addListener(() {
                if (mounted) setState(() {});
              })
              ..start();
        _slow = Timer.periodic(
          const Duration(seconds: 5),
          (_) => _refreshDetail(),
        );
      }
    } catch (e) {
      if (mounted) setState(() => _loadError = e);
    }
  }

  Future<void> _refreshDetail() async {
    try {
      final d = await _repo.journey(widget.journeyId);
      if (mounted && d != null) setState(() => _detail = d);
    } catch (_) {
      // the live poller shows the connection state
    }
  }

  @override
  void dispose() {
    _poller?.dispose();
    _slow?.cancel();
    super.dispose();
  }

  Future<void> _send(SimCommand c, {int? value}) async {
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final live = await _repo.command(
        widget.journeyId,
        c,
        newClientRequestId('sim'),
        value: value,
      );
      _poller?.offer(live);
      if (c == SimCommand.turnLeft ||
          c == SimCommand.turnRight ||
          c == SimCommand.goStraight) {
        _message = live.pendingTurn == null
            ? null
            : 'OK – at the next junction (${live.segmentTo}) the truck goes ${live.pendingTurn}.';
        _messageTone = Tone.info;
      }
    } on AppFailure catch (e) {
      _message = e.message;
      _messageTone = Tone.danger;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _report() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => _IssueDialog(repo: _repo, journeyId: widget.journeyId),
    );
    if (ok == true && mounted) {
      showMessage(
        context,
        'Problem reported to the warehouse, the receiver and the regulator.',
        success: true,
      );
      unawaited(_refreshDetail());
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(simulationRepositoryProvider).supported;
    final refs = ref.watch(referenceDataProvider).value;
    return PageBody(
      children: [
        BackLink(label: widget.backLabel, path: widget.backPath),
        PageHeader(
          title: 'Journey ${widget.journeyId}',
          subtitle: 'Live truck simulation on a fictional road network – not real GPS.',
          badge: const DemoTag(label: 'Simulated'),
        ),
        if (!supported)
          const MessageBox(
            tone: Tone.warning,
            title: 'Needs Emulator/API mode',
            message: r'The truck simulation runs on the local server so every screen shows the same truck. Start the app with scripts\start-all.ps1.',
          )
        else if (_loadError != null)
          ErrorView(error: _loadError!, onRetry: _load)
        else if (_detail == null || _network == null)
          const LoadingView(message: 'Loading the journey…')
        else if (_detail!.summary.legacy)
          MessageBox(
            tone: Tone.info,
            title: 'Older illustrative journey',
            message: _detail!.note,
          )
        else
          _body(context, refs),
      ],
    );
  }

  /// The receiving organisation (distributor or pharmacy of the destination) – others stay read-only.
  bool _isReceiver(SimJourneyDetail d) {
    final u = ref.read(sessionProvider);
    if (u == null ||
        (u.role != UserRole.distributor && u.role != UserRole.pharmacy)) {
      return false;
    }
    return u.organizationId != null &&
        d.summary.destination.organizationId == u.organizationId;
  }

  Widget _body(BuildContext context, ReferenceData? refs) {
    final d = _detail!;
    final p = _poller!;
    final live = p.value ?? d.summary.live;
    final compact = context.screenSize == ScreenSize.compact;
    final names = {
      for (final f in refs?.facilities.values ?? const <Facility>[])
        f.id: f.name,
    };
    if (live == null) return const LoadingView();
    final stale = p.isStale;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _ConnectionBar(poller: p, live: live),
        const SizedBox(height: Gap.sm),
        if (live.status == JourneyStatus.arrived)
          const MessageBox(
            key: Key('arrival-message'),
            tone: Tone.success,
            title: 'Arrived',
            message: arrivalMessage,
          ),
        if (live.status == JourneyStatus.completed)
          const MessageBox(
            key: Key('completed-message'),
            tone: Tone.success,
            title: 'Delivered',
            message: completedMessage,
          ),
        if (_isReceiver(d) &&
            (d.summary.shipment.status == ShipmentStatus.awaitingReceipt ||
                d.summary.shipment.status ==
                    ShipmentStatus.partiallyReceived) &&
            live.status == JourneyStatus.arrived)
          Padding(
            padding: const EdgeInsets.only(top: Gap.sm),
            child: Align(
              alignment: Alignment.centerLeft,
              child: FilledButton.icon(
                key: const Key('scan-and-receive'),
                onPressed: () => context.go(
                  '/${ref.read(sessionProvider)!.role.wire}/incoming/${d.summary.shipment.id}/receive',
                ),
                icon: const Icon(Icons.qr_code_scanner),
                label: const Text('Scan and receive'),
              ),
            ),
          ),
        if (live.offRoute)
          const Padding(
            padding: EdgeInsets.only(top: Gap.sm),
            child: MessageBox(
              tone: Tone.warning,
              title: 'Off the planned route',
              message: 'The truck left the planned (teal) route. A rule-based route-deviation alert was raised. The truck is guided back towards the destination.',
            ),
          ),
        if (live.fault != null)
          Padding(
            padding: const EdgeInsets.only(top: Gap.sm),
            child: MessageBox(
              tone: Tone.danger,
              title: 'Simulation problem',
              message: live.fault!,
            ),
          ),
        const SizedBox(height: Gap.sm),
        ResponsiveColumns(
          leftFlex: 3,
          rightFlex: 2,
          left: [
            Card(
              clipBehavior: Clip.antiAlias,
              child: SizedBox(
                height: compact ? 300 : 460,
                child: RoadMap(
                  key: const Key('road-map'),
                  network: _network!,
                  route: d.route,
                  facilityNames: names,
                  stale: stale,
                  trucks: [
                    MapTruck(
                      live: live,
                      label: d.summary.truck?.registrationNo,
                      highlighted: true,
                    ),
                  ],
                ),
              ),
            ),
          ],
          right: [
            _StatusPanel(detail: d, live: live, stale: stale),
            const SizedBox(height: Gap.md),
            if (d.canControl)
              _Controls(
                live: live,
                busy: _busy,
                onCommand: _send,
                onReport: _report,
                multipliers: d.multipliers,
              )
            else if (live.status == JourneyStatus.completed)
              const MessageBox(
                key: Key('journey-finished'),
                tone: Tone.neutral,
                title: 'Journey finished',
                message: 'The delivery was confirmed, so this truck can no longer be driven on this journey. The route, events and sensor history stay available.',
              ),
            if (!d.canControl && live.status == JourneyStatus.completed)
              EvidencePanel(refId: d.summary.shipment.id)
            else
              const MessageBox(
                key: Key('view-only'),
                tone: Tone.neutral,
                title: 'View only',
                message: 'Only the assigned driver controls this truck. You see the same server state as everyone else.',
              ),
            if (_message != null) ...[
              const SizedBox(height: Gap.sm),
              MessageBox(
                key: const Key('command-message'),
                tone: _messageTone,
                message: _message!,
              ),
            ],
          ],
        ),
        const SizedBox(height: Gap.lg),
        if (d.devices.isNotEmpty) ...[
          Text(
            'Truck sensors (simulated)',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: Gap.sm),
          for (final s in d.devices)
            SensorCard(sensor: s, onChanged: _refreshDetail),
          const SizedBox(height: Gap.lg),
        ],
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Journey events',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: Gap.xs),
                for (final e in d.events.reversed.take(12))
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      e.kind.startsWith('deviation')
                          ? Icons.alt_route
                          : e.kind == 'arrived'
                          ? Icons.flag
                          : Icons.circle,
                      size: 16,
                      color: e.kind == 'deviation_started'
                          ? AppColors.warning
                          : AppColors.teal,
                    ),
                    title: Text(e.message),
                    subtitle: Text(formatDateTime(e.at)),
                  ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class _ConnectionBar extends StatelessWidget {
  const _ConnectionBar({required this.poller, required this.live});
  final LivePoller<LiveJourney> poller;
  final LiveJourney live;

  @override
  Widget build(BuildContext context) {
    final (color, text) = switch (poller.isStale
        ? LiveConnection.stale
        : poller.connection) {
      LiveConnection.live => (AppColors.success, 'Live – updated every second'),
      LiveConnection.reconnecting => (AppColors.warning, 'Reconnecting…'),
      LiveConnection.stale => (
        AppColors.danger,
        'Connection lost – the position shown is NOT current',
      ),
      LiveConnection.connecting => (AppColors.textMuted, 'Connecting…'),
    };
    return Row(
      key: const Key('connection-bar'),
      children: [
        Icon(Icons.circle, size: 12, color: color),
        const SizedBox(width: Gap.xs),
        Expanded(
          child: Text(
            '$text · last update ${formatTimeOnly(poller.lastSuccess ?? live.updatedAt)} · update #${live.sequence}'
            '${poller.lastLatency != null ? ' · ${poller.lastLatency!.inMilliseconds} ms' : ''}',
            style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
          ),
        ),
      ],
    );
  }
}

class _StatusPanel extends StatelessWidget {
  const _StatusPanel({
    required this.detail,
    required this.live,
    required this.stale,
  });
  final SimJourneyDetail detail;
  final LiveJourney live;
  final bool stale;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final s = detail.summary;
    final mins = (live.simElapsedSec / 60).floor();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                StatusChip(
                  live.status.label,
                  tone: toneForJourney(live.status),
                ),
                const SizedBox(width: Gap.sm),
                Expanded(
                  child: Text(
                    '${s.source.name} → ${s.destination.name}',
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.md),
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(
                  stale ? '–' : live.speedKph.toStringAsFixed(0),
                  key: const Key('speed-value'),
                  style: theme.textTheme.displaySmall?.copyWith(
                    fontWeight: FontWeight.w800,
                    color: AppColors.navy,
                  ),
                ),
                const SizedBox(width: Gap.xs),
                const Padding(
                  padding: EdgeInsets.only(bottom: 8),
                  child: Text('km/h'),
                ),
                const Spacer(),
                Text(
                  'time ×${live.clockMultiplier}',
                  key: const Key('time-multiplier'),
                  style: const TextStyle(
                    fontWeight: FontWeight.w700,
                    color: AppColors.teal,
                  ),
                ),
              ],
            ),
            Text(
              'Target ${live.targetSpeedKph} km/h. Time ×${live.clockMultiplier} only makes simulation time run faster – the vehicle speed stays the same.',
              style: const TextStyle(fontSize: 11, color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.md),
            Text(
              'Progress ${live.progressPct.toStringAsFixed(0)} %',
              key: const Key('progress-text'),
            ),
            const SizedBox(height: Gap.xs),
            ClipRRect(
              borderRadius: BorderRadius.circular(6),
              child: LinearProgressIndicator(
                value: live.progressPct / 100,
                minHeight: 12,
                color: AppColors.teal,
              ),
            ),
            const SizedBox(height: Gap.sm),
            SummaryList(
              rows: [
                (
                  'Driven',
                  '${live.distanceKm.toStringAsFixed(2)} of ${live.plannedDistanceKm.toStringAsFixed(1)} km planned',
                ),
                ('Simulated time', '$mins min'),
                (
                  'Next junction',
                  live.status == JourneyStatus.arrived ? '–' : live.segmentTo,
                ),
                ('Driver', s.driver?.displayName ?? '–'),
                (
                  'Truck',
                  '${s.truck?.registrationNo ?? '–'} · ${s.cartonCount} cartons',
                ),
                ('Shipment', '${s.shipment.id} · ${s.shipment.status.label}'),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _Controls extends StatelessWidget {
  const _Controls({
    required this.live,
    required this.busy,
    required this.onCommand,
    required this.onReport,
    required this.multipliers,
  });
  final LiveJourney live;
  final bool busy;
  final Future<void> Function(SimCommand, {int? value}) onCommand;
  final VoidCallback onReport;
  final List<int> multipliers;

  @override
  Widget build(BuildContext context) {
    final st = live.status;
    final arrived =
        st == JourneyStatus.arrived || st == JourneyStatus.completed;
    final opts = live.junctionOptions;
    Widget big(
      Key key,
      IconData icon,
      String label,
      VoidCallback? onTap, {
      bool primary = false,
    }) => SizedBox(
      height: 56,
      child: primary
          ? FilledButton.icon(
              key: key,
              onPressed: busy ? null : onTap,
              icon: Icon(icon),
              label: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(label, maxLines: 1),
              ),
            )
          : OutlinedButton.icon(
              key: key,
              onPressed: busy ? null : onTap,
              icon: Icon(icon),
              label: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(label, maxLines: 1),
              ),
            ),
    );
    String turnHelp() {
      if (arrived) return 'The journey has ended.';
      if (opts.isEmpty) {
        return 'No junction ahead – the next stop is the destination.';
      }
      final names = {
        'left': 'left',
        'straight': 'straight on',
        'right': 'right',
      };
      return 'At the next junction (${live.segmentTo}) you can go: ${opts.keys.map((k) => names[k]).join(', ')}.'
          '${live.pendingTurn != null ? ' Chosen: ${live.pendingTurn}.' : ''}';
    }

    return Card(
      key: const Key('driver-controls'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Drive', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: Gap.sm),
            if (st == JourneyStatus.ready)
              big(
                const Key('sim-play'),
                Icons.play_arrow,
                'Play – start driving',
                () => onCommand(SimCommand.play),
                primary: true,
              )
            else if (st == JourneyStatus.moving)
              big(
                const Key('sim-pause'),
                Icons.pause,
                'Pause',
                () => onCommand(SimCommand.pause),
                primary: true,
              )
            else if (st == JourneyStatus.paused)
              big(
                const Key('sim-resume'),
                Icons.play_arrow,
                'Resume',
                () => onCommand(SimCommand.resume),
                primary: true,
              )
            else
              const Text(arrivalMessage),
            const SizedBox(height: Gap.md),
            Row(
              children: [
                Expanded(
                  child: big(
                    const Key('sim-left'),
                    Icons.turn_left,
                    'Left',
                    arrived || !opts.containsKey('left')
                        ? null
                        : () => onCommand(SimCommand.turnLeft),
                  ),
                ),
                const SizedBox(width: Gap.xs),
                Expanded(
                  child: big(
                    const Key('sim-straight'),
                    Icons.straight,
                    'Straight',
                    arrived || !opts.containsKey('straight')
                        ? null
                        : () => onCommand(SimCommand.goStraight),
                  ),
                ),
                const SizedBox(width: Gap.xs),
                Expanded(
                  child: big(
                    const Key('sim-right'),
                    Icons.turn_right,
                    'Right',
                    arrived || !opts.containsKey('right')
                        ? null
                        : () => onCommand(SimCommand.turnRight),
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.xs),
            Text(
              turnHelp(),
              key: const Key('turn-help'),
              style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.md),
            Row(
              children: [
                Expanded(
                  child: big(
                    const Key('sim-slower'),
                    Icons.remove,
                    'Slower',
                    arrived || live.targetSpeedKph <= 10
                        ? null
                        : () => onCommand(SimCommand.slowDown),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: Gap.sm),
                  child: Text(
                    '${live.targetSpeedKph} km/h',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                Expanded(
                  child: big(
                    const Key('sim-faster'),
                    Icons.add,
                    'Faster',
                    arrived || live.targetSpeedKph >= 80
                        ? null
                        : () => onCommand(SimCommand.speedUp),
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.xs),
            const Text(
              'Speed range 10–80 km/h.',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.md),
            const Text(
              'Simulation time',
              style: TextStyle(fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: Gap.xs),
            Wrap(
              spacing: Gap.xs,
              children: [
                for (final m in multipliers)
                  ChoiceChip(
                    key: Key('sim-time-$m'),
                    label: Text('${m}x'),
                    selected: live.clockMultiplier == m,
                    onSelected: busy || arrived
                        ? null
                        : (_) =>
                              onCommand(SimCommand.setTimeMultiplier, value: m),
                  ),
              ],
            ),
            const SizedBox(height: Gap.md),
            OutlinedButton.icon(
              key: const Key('sim-report'),
              onPressed: arrived ? null : onReport,
              icon: const Icon(Icons.report_problem_outlined),
              label: const Text('Report a problem'),
            ),
          ],
        ),
      ),
    );
  }
}

class _IssueDialog extends StatefulWidget {
  const _IssueDialog({required this.repo, required this.journeyId});
  final SimulationRepository repo;
  final String journeyId;

  @override
  State<_IssueDialog> createState() => _IssueDialogState();
}

class _IssueDialogState extends State<_IssueDialog> {
  String _kind = 'breakdown';
  final _note = TextEditingController();
  String? _error;
  bool _busy = false;
  final _crid = newClientRequestId('journey-issue');

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (_note.text.trim().length < 5) {
      setState(() => _error = 'Describe the problem (at least 5 characters).');
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.repo.reportIssue(
        widget.journeyId,
        _kind,
        _note.text.trim(),
        _crid,
      );
      if (mounted) Navigator.of(context).pop(true);
    } on AppFailure catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Report a journey problem'),
    content: SizedBox(
      width: 380,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          DropdownButtonFormField<String>(
            initialValue: _kind,
            decoration: const InputDecoration(labelText: 'What happened?'),
            items: const [
              DropdownMenuItem(
                value: 'breakdown',
                child: Text('Vehicle breakdown'),
              ),
              DropdownMenuItem(
                value: 'traffic',
                child: Text('Traffic / road closed'),
              ),
              DropdownMenuItem(value: 'weather', child: Text('Bad weather')),
              DropdownMenuItem(value: 'cargo', child: Text('Cargo problem')),
              DropdownMenuItem(value: 'other', child: Text('Something else')),
            ],
            onChanged: (v) => setState(() => _kind = v ?? _kind),
          ),
          const SizedBox(height: Gap.md),
          TextField(
            key: const Key('issue-note'),
            controller: _note,
            maxLines: 3,
            maxLength: 500,
            decoration: InputDecoration(
              labelText: 'Describe it',
              errorText: _error,
            ),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(false),
        child: const Text('Cancel'),
      ),
      FilledButton(
        key: const Key('issue-send'),
        onPressed: _busy ? null : _send,
        child: const Text('Report'),
      ),
    ],
  );
}
