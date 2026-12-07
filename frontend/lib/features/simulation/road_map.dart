import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../core/tokens.dart';
import '../../repositories/simulation_repository.dart';

/// One truck to draw. Positions are the SERVER's; the widget only animates
/// between two confirmed positions (visual smoothing, never new state).
class MapTruck {
  const MapTruck({required this.live, this.label, this.highlighted = false});
  final LiveJourney live;
  final String? label;
  final bool highlighted;
}

/// Map-style view of the fictional road network.
class RoadMap extends StatefulWidget {
  const RoadMap({
    super.key,
    required this.network,
    required this.trucks,
    this.route,
    this.facilityNames = const {},
    this.stale = false,
  });

  final RoadNetwork network;
  final List<MapTruck> trucks;
  final PlannedRoute? route;
  final Map<String, String> facilityNames;

  /// True when the last confirmed update is too old: trucks are drawn faded and
  /// no movement is invented.
  final bool stale;

  @override
  State<RoadMap> createState() => _RoadMapState();
}

class _RoadMapState extends State<RoadMap> with SingleTickerProviderStateMixin {
  late final AnimationController _anim = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 900),
  )..value = 1;
  final Map<String, (Offset, Offset, double, double)> _moves = {};

  @override
  void didUpdateWidget(RoadMap old) {
    super.didUpdateWidget(old);
    final before = {for (final t in old.trucks) t.live.journeyId: t.live};
    var animate = false;
    for (final t in widget.trucks) {
      final prev = before[t.live.journeyId];
      final now = Offset(t.live.x, t.live.y);
      final from = prev == null
          ? now
          : _current(t.live.journeyId) ?? Offset(prev.x, prev.y);
      // Only animate a real forward update of a moving truck; otherwise snap.
      final moving =
          prev != null &&
          t.live.sequence > prev.sequence &&
          t.live.status.wire == 'moving';
      _moves[t.live.journeyId] = (
        moving ? from : now,
        now,
        prev?.headingDeg ?? t.live.headingDeg,
        t.live.headingDeg,
      );
      animate |= moving;
    }
    if (animate) _anim.forward(from: 0);
  }

  Offset? _current(String id) {
    final m = _moves[id];
    if (m == null) return null;
    return Offset.lerp(m.$1, m.$2, _anim.value);
  }

  @override
  void dispose() {
    _anim.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _anim,
      builder: (context, _) => CustomPaint(
        painter: _RoadPainter(
          network: widget.network,
          route: widget.route,
          trucks: [
            for (final t in widget.trucks)
              (
                t,
                _current(t.live.journeyId) ?? Offset(t.live.x, t.live.y),
                t.live.headingDeg,
              ),
          ],
          names: widget.facilityNames,
          stale: widget.stale,
        ),
        child: Semantics(
          label:
              'Simulated road map. ${widget.trucks.map((t) => '${t.label ?? t.live.journeyId}: ${t.live.status.label}, ${t.live.progressPct.round()} percent').join('. ')}',
          child: const SizedBox.expand(),
        ),
      ),
    );
  }
}

class _RoadPainter extends CustomPainter {
  _RoadPainter({
    required this.network,
    required this.route,
    required this.trucks,
    required this.names,
    required this.stale,
  });
  final RoadNetwork network;
  final PlannedRoute? route;
  final List<(MapTruck, Offset, double)> trucks;
  final Map<String, String> names;
  final bool stale;

  @override
  void paint(Canvas canvas, Size size) {
    final xs = network.nodes.values.map((n) => n.x);
    final ys = network.nodes.values.map((n) => n.y);
    final minX = xs.reduce(math.min) - 0.8, maxX = xs.reduce(math.max) + 0.8;
    final minY = ys.reduce(math.min) - 0.8, maxY = ys.reduce(math.max) + 0.8;
    final scale = math.min(
      size.width / (maxX - minX),
      size.height / (maxY - minY),
    );
    final dx = (size.width - (maxX - minX) * scale) / 2,
        dy = (size.height - (maxY - minY) * scale) / 2;
    Offset p(double x, double y) =>
        Offset(dx + (x - minX) * scale, size.height - dy - (y - minY) * scale);
    Offset pn(String id) => p(network.nodes[id]!.x, network.nodes[id]!.y);

    // background + simple "blocks" between roads (decoration)
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = const Color(0xFFEFF3F1),
    );
    final block = Paint()..color = const Color(0xFFDDE7E1);
    for (var c = 0; c < 5; c++) {
      for (var r = 0; r < 3; r++) {
        final a = p(c * 1.6 + 0.25, r * 1.6 + 0.25),
            b = p(c * 1.6 + 1.35, r * 1.6 + 1.35);
        canvas.drawRRect(
          RRect.fromRectAndRadius(
            Rect.fromPoints(a, b),
            const Radius.circular(6),
          ),
          block,
        );
      }
    }
    final road = Paint()
      ..color = const Color(0xFFB8C2CC)
      ..strokeWidth = math.max(5, scale * 0.16)
      ..strokeCap = StrokeCap.round;
    for (final s in network.segments) {
      canvas.drawLine(pn(s.from), pn(s.to), road);
    }
    final r = route;
    if (r != null) {
      final planned = Paint()
        ..color = AppColors.teal.withValues(alpha: 0.55)
        ..strokeWidth = math.max(6, scale * 0.2)
        ..strokeCap = StrokeCap.round;
      for (var i = 0; i < r.nodes.length - 1; i++) {
        canvas.drawLine(pn(r.nodes[i]), pn(r.nodes[i + 1]), planned);
      }
    }
    // travelled path of each truck (node to node, then to its current position)
    for (final (t, pos, _) in trucks) {
      final travelled = Paint()
        ..color = (t.highlighted
            ? AppColors.navy
            : AppColors.navy.withValues(alpha: 0.5))
        ..strokeWidth = math.max(3, scale * 0.08)
        ..strokeCap = StrokeCap.round;
      final nodes = t.live.travelledNodes
          .where(network.nodes.containsKey)
          .toList();
      for (var i = 0; i < nodes.length - 1; i++) {
        canvas.drawLine(pn(nodes[i]), pn(nodes[i + 1]), travelled);
      }
      if (nodes.isNotEmpty) {
        canvas.drawLine(pn(nodes.last), p(pos.dx, pos.dy), travelled);
      }
    }
    // junctions and facilities
    for (final n in network.nodes.values) {
      final c = pn(n.id);
      if (n.kind == 'facility') {
        canvas.drawRRect(
          RRect.fromRectAndRadius(
            Rect.fromCenter(center: c, width: 18, height: 18),
            const Radius.circular(4),
          ),
          Paint()..color = AppColors.navy,
        );
        _text(
          canvas,
          names[n.facilityId] ?? n.label,
          c + const Offset(0, 14),
          11,
          AppColors.navy,
          bold: true,
          bounds: size,
        );
      } else {
        canvas.drawCircle(c, 4, Paint()..color = Colors.white);
        canvas.drawCircle(
          c,
          4,
          Paint()
            ..color = const Color(0xFF8795A1)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.5,
        );
        _text(
          canvas,
          n.label,
          c + const Offset(0, -16),
          9,
          const Color(0xFF6B7785),
        );
      }
    }
    // trucks – trucks at (almost) the same spot get their labels stacked
    final labelSlots = <String, int>{};
    for (final (t, pos, heading) in trucks) {
      final c = p(pos.dx, pos.dy);
      final spot = '${(c.dx / 12).round()}:${(c.dy / 12).round()}';
      final slot = labelSlots[spot] = (labelSlots[spot] ?? -1) + 1;
      canvas.save();
      canvas.translate(c.dx, c.dy);
      canvas.rotate(-heading * math.pi / 180);
      final body = Paint()
        ..color = (stale
            ? Colors.grey
            : t.live.offRoute
            ? AppColors.warning
            : (t.highlighted ? AppColors.teal : AppColors.navy));
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          const Rect.fromLTWH(-13, -8, 26, 16),
          const Radius.circular(4),
        ),
        body,
      );
      canvas.drawRect(
        const Rect.fromLTWH(7, -6, 5, 12),
        Paint()..color = Colors.white.withValues(alpha: 0.85),
      );
      canvas.restore();
      _text(
        canvas,
        t.label ?? t.live.journeyId,
        c +
            Offset(
              0,
              -18 - 12.0 * slot,
            ), // above the truck: facility names are below
        10,
        Colors.black87,
        bold: true,
        bounds: size,
      );
    }
    _text(
      canvas,
      'SIMULATED – fictional road network (not real geography)',
      Offset(size.width / 2, size.height - 12),
      10,
      const Color(0xFF6B7785),
      bounds: size,
    );
  }

  void _text(
    Canvas canvas,
    String s,
    Offset center,
    double size,
    Color color, {
    bool bold = false,
    Size? bounds,
  }) {
    final tp = TextPainter(
      text: TextSpan(
        text: s,
        style: TextStyle(
          fontSize: size,
          color: color,
          fontWeight: bold ? FontWeight.w700 : FontWeight.w400,
        ),
      ),
      textDirection: TextDirection.ltr,
      maxLines: 1,
    )..layout(maxWidth: bounds == null ? 220 : math.max(40, bounds.width - 8));
    var x = center.dx - tp.width / 2;
    if (bounds != null) {
      // keep the whole label inside the map (no cut-off names at the edges)
      x = x.clamp(4.0, math.max(4.0, bounds.width - tp.width - 4));
    }
    tp.paint(canvas, Offset(x, center.dy - tp.height / 2));
  }

  @override
  bool shouldRepaint(covariant _RoadPainter old) => true;
}
