import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show rootBundle;

import '../../core/tokens.dart';

/// Offline India state / union-territory map (Stage 10, Module B).
///
/// Boundaries: the bundled asset `assets/maps/india_states.geojson` (DataMeet community derivative of Survey of
/// India boundaries, CC BY 4.0 – see assets/maps/ATTRIBUTION.txt and docs/MAP_DATA_PROVENANCE.md). Nothing is
/// fetched from the internet: no tiles, no map API, no key. Zoom uses the + / − / reset buttons, dragging pans;
/// tap or hover shows a region. Very small regions (e.g. Lakshadweep) are also reachable through the accessible
/// region list next to the map.

const mapAsset = 'assets/maps/india_states.geojson';

class IndiaRegion {
  IndiaRegion(this.code, this.name, this.kind, this.polygons);
  final String code;
  final String name;
  final String kind;

  /// polygons → rings → (longitude, latitude)
  final List<List<List<Offset>>> polygons;
}

class IndiaMapData {
  IndiaMapData(this.regions)
    : minLon = _ext(regions, (o) => o.dx, math.min),
      maxLon = _ext(regions, (o) => o.dx, math.max),
      minLat = _ext(regions, (o) => o.dy, math.min),
      maxLat = _ext(regions, (o) => o.dy, math.max);
  final List<IndiaRegion> regions;
  final double minLon, maxLon, minLat, maxLat;

  static double _ext(
    List<IndiaRegion> rs,
    double Function(Offset) f,
    double Function(double, double) pick,
  ) {
    double? v;
    for (final r in rs) {
      for (final p in r.polygons) {
        for (final ring in p) {
          for (final o in ring) {
            v = v == null ? f(o) : pick(v, f(o));
          }
        }
      }
    }
    return v ?? 0;
  }

  static IndiaMapData parse(String text) {
    final gj = jsonDecode(text) as Map<String, dynamic>;
    final out = <IndiaRegion>[];
    for (final f in gj['features'] as List) {
      final props = (f as Map)['properties'] as Map;
      final g = f['geometry'] as Map;
      final coords = g['type'] == 'MultiPolygon'
          ? g['coordinates'] as List
          : [g['coordinates'] as List];
      out.add(
        IndiaRegion(
          props['code'] as String,
          props['name'] as String,
          props['kind'] as String,
          [
            for (final poly in coords)
              [
                for (final ring in poly as List)
                  [
                    for (final pt in ring as List)
                      Offset(
                        ((pt as List)[0] as num).toDouble(),
                        (pt[1] as num).toDouble(),
                      ),
                  ],
              ],
          ],
        ),
      );
    }
    return IndiaMapData(out);
  }
}

IndiaMapData? _cached;

Future<IndiaMapData> loadIndiaMap([AssetBundle? bundle]) async {
  if (_cached != null) return _cached!;
  final text = await (bundle ?? rootBundle).loadString(mapAsset);
  return _cached = IndiaMapData.parse(text);
}

/// Colour classes (docs/GEOGRAPHIC_SURVEILLANCE_SPEC.md §6). Wording: recorded review activity – never "risk".
const classColors = <String, Color>{
  'no_records': Color(0xFFE2E8F0),
  'observed_zero': Color(0xFFECFDF5),
  'insufficient_evidence': Color(0xFFF8FAFC),
  'low': Color(0xFFBFDBFE),
  'moderate': Color(0xFF60A5FA),
  'high': Color(0xFF1D4ED8),
};
const classLabels = <String, String>{
  'no_records': 'No observed records',
  'observed_zero': 'Observed, zero recorded',
  'insufficient_evidence': 'Too little evidence for a rate',
  'low': 'Low recorded activity',
  'moderate': 'Moderate recorded activity',
  'high': 'High recorded activity',
};

class IndiaMap extends StatefulWidget {
  const IndiaMap({
    super.key,
    required this.data,
    required this.classByCode,
    this.valueByCode = const {},
    this.selected,
    this.onSelect,
    this.height = 520,
  });
  final IndiaMapData data;
  final Map<String, String> classByCode;
  final Map<String, String> valueByCode;
  final String? selected;
  final ValueChanged<String>? onSelect;
  final double height;

  @override
  State<IndiaMap> createState() => _IndiaMapState();
}

class _IndiaMapState extends State<IndiaMap> {
  final _tc = TransformationController();
  String? _hover;
  _Projected? _proj;

  @override
  void dispose() {
    _tc.dispose();
    super.dispose();
  }

  _Projected _project(Size size) {
    if (_proj != null && _proj!.size == size) return _proj!;
    final d = widget.data;
    const lat0 = 22.0 * math.pi / 180;
    final kx = math.cos(lat0);
    final w = (d.maxLon - d.minLon) * kx;
    final h = d.maxLat - d.minLat;
    final s = math.min((size.width - 16) / w, (size.height - 16) / h);
    final ox = (size.width - w * s) / 2, oy = (size.height - h * s) / 2;
    Offset p(Offset ll) =>
        Offset(ox + (ll.dx - d.minLon) * kx * s, oy + (d.maxLat - ll.dy) * s);
    final paths = <String, Path>{};
    final centres = <String, Offset>{};
    for (final r in d.regions) {
      final path = Path()..fillType = PathFillType.evenOdd;
      var best = 0.0;
      Offset? c;
      for (final poly in r.polygons) {
        for (final ring in poly) {
          if (ring.isEmpty) continue;
          path.moveTo(p(ring.first).dx, p(ring.first).dy);
          for (final o in ring.skip(1)) {
            final q = p(o);
            path.lineTo(q.dx, q.dy);
          }
          path.close();
        }
        final b = Path();
        for (final o in poly.first) {
          final q = p(o);
          b.lineTo(q.dx, q.dy);
        }
        final bounds = b.getBounds();
        final area = bounds.width * bounds.height;
        if (area >= best) {
          best = area;
          c = bounds.center;
        }
      }
      paths[r.code] = path;
      centres[r.code] = c ?? Offset.zero;
    }
    return _proj = _Projected(size, paths, centres);
  }

  String? _hit(Offset local) {
    final proj = _proj;
    if (proj == null) return null;
    for (final e in proj.paths.entries) {
      if (e.value.contains(local)) return e.key;
    }
    return null;
  }

  void _zoom(double f, Size view) {
    final cur = _tc.value.getMaxScaleOnAxis();
    final next = (cur * f).clamp(0.8, 6.0);
    final k = next / cur;
    final m = Matrix4.identity()
      ..translateByDouble(view.width / 2, view.height / 2, 0, 1)
      ..scaleByDouble(k, k, 1, 1)
      ..translateByDouble(-view.width / 2, -view.height / 2, 0, 1);
    _tc.value = m.multiplied(_tc.value);
  }

  @override
  Widget build(BuildContext context) {
    final regionNames = {for (final r in widget.data.regions) r.code: r.name};
    return SizedBox(
      height: widget.height,
      child: LayoutBuilder(
        builder: (context, c) {
          final size = Size(c.maxWidth, widget.height);
          final proj = _project(size);
          final hover = _hover;
          return Stack(
            children: [
              InteractiveViewer(
                transformationController: _tc,
                scaleEnabled: false,
                boundaryMargin: const EdgeInsets.all(120),
                child: MouseRegion(
                  onHover: (e) {
                    final h = _hit(e.localPosition);
                    if (h != _hover) setState(() => _hover = h);
                  },
                  onExit: (_) => setState(() => _hover = null),
                  child: GestureDetector(
                    key: const Key('india-map-canvas'),
                    onTapUp: (e) {
                      final h = _hit(e.localPosition);
                      if (h != null) widget.onSelect?.call(h);
                    },
                    child: CustomPaint(
                      size: size,
                      painter: _MapPainter(
                        proj: proj,
                        classByCode: widget.classByCode,
                        selected: widget.selected,
                        hover: hover,
                      ),
                    ),
                  ),
                ),
              ),
              if (hover != null)
                Positioned(
                  left: 8,
                  top: 8,
                  child: Card(
                    key: const Key('map-hover'),
                    child: Padding(
                      padding: const EdgeInsets.all(Gap.sm),
                      child: Text(
                        '${regionNames[hover]} · '
                        '${widget.valueByCode[hover] ?? classLabels[widget.classByCode[hover]] ?? ''}',
                      ),
                    ),
                  ),
                ),
              Positioned(
                right: 6,
                top: 6,
                child: Card(
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      IconButton(
                        key: const Key('map-zoom-in'),
                        tooltip: 'Zoom in',
                        onPressed: () => _zoom(1.3, size),
                        icon: const Icon(Icons.zoom_in),
                      ),
                      IconButton(
                        key: const Key('map-zoom-out'),
                        tooltip: 'Zoom out',
                        onPressed: () => _zoom(1 / 1.3, size),
                        icon: const Icon(Icons.zoom_out),
                      ),
                      IconButton(
                        key: const Key('map-reset'),
                        tooltip: 'Reset view',
                        onPressed: () => _tc.value = Matrix4.identity(),
                        icon: const Icon(Icons.center_focus_strong),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

class _Projected {
  _Projected(this.size, this.paths, this.centres);
  final Size size;
  final Map<String, Path> paths;
  final Map<String, Offset> centres;
}

class _MapPainter extends CustomPainter {
  _MapPainter({
    required this.proj,
    required this.classByCode,
    required this.selected,
    required this.hover,
  });
  final _Projected proj;
  final Map<String, String> classByCode;
  final String? selected;
  final String? hover;

  @override
  void paint(Canvas canvas, Size size) {
    final border = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 0.7
      ..color = const Color(0xFF64748B);
    for (final e in proj.paths.entries) {
      final cls = classByCode[e.key] ?? 'no_records';
      canvas.drawPath(e.value, Paint()..color = classColors[cls]!);
      if (cls == 'insufficient_evidence') {
        // hatching: "too little evidence" is visibly different from "zero"
        canvas.save();
        canvas.clipPath(e.value);
        final b = e.value.getBounds();
        final hatch = Paint()
          ..color = const Color(0xFF94A3B8)
          ..strokeWidth = 0.8;
        for (var x = b.left - b.height; x < b.right; x += 6) {
          canvas.drawLine(
            Offset(x, b.bottom),
            Offset(x + b.height, b.top),
            hatch,
          );
        }
        canvas.restore();
      }
      canvas.drawPath(e.value, border);
    }
    for (final code in [hover, selected]) {
      if (code == null || proj.paths[code] == null) continue;
      canvas.drawPath(
        proj.paths[code]!,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = code == selected ? 2.6 : 1.8
          ..color = code == selected ? AppColors.warning : AppColors.navy,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _MapPainter old) =>
      old.classByCode != classByCode ||
      old.selected != selected ||
      old.hover != hover ||
      old.proj != proj;
}

class MapLegend extends StatelessWidget {
  const MapLegend({super.key});
  @override
  Widget build(BuildContext context) => Wrap(
    spacing: Gap.md,
    runSpacing: Gap.xs,
    children: [
      for (final e in classLabels.entries)
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 16,
              height: 12,
              decoration: BoxDecoration(
                color: classColors[e.key],
                border: Border.all(color: const Color(0xFF64748B), width: 0.7),
              ),
              child: e.key == 'insufficient_evidence'
                  ? const Center(
                      child: Text(
                        '/',
                        style: TextStyle(fontSize: 9, height: 1),
                      ),
                    )
                  : null,
            ),
            const SizedBox(width: 4),
            Flexible(
              child: Text(e.value, style: const TextStyle(fontSize: 12)),
            ),
          ],
        ),
    ],
  );
}
