import 'demo_clock.dart';

const _months = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', //
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
];

/// All stored timestamps are UTC. The demo displays them in India Standard
/// Time (UTC+5:30) without depending on the device time zone.
DateTime _toIst(DateTime utc) =>
    utc.toUtc().add(const Duration(hours: 5, minutes: 30));

String formatDate(DateTime value) {
  final d = _toIst(value);
  return '${d.day} ${_months[d.month - 1]} ${d.year}';
}

String formatDateTime(DateTime value) {
  final d = _toIst(value);
  final hh = d.hour.toString().padLeft(2, '0');
  final mm = d.minute.toString().padLeft(2, '0');
  return '${formatDate(value)}, $hh:$mm';
}

/// "5 min ago", "3 days ago", "in 20 days" relative to [DemoClock.now].
String formatRelative(DateTime value, {DateTime? now}) {
  final reference = now ?? DemoClock.now;
  final diff = value.difference(reference);
  final future = !diff.isNegative;
  final abs = diff.abs();
  String unit;
  if (abs.inMinutes < 1) return 'just now';
  if (abs.inMinutes < 60) {
    unit = '${abs.inMinutes} min';
  } else if (abs.inHours < 24) {
    unit = '${abs.inHours} h';
  } else if (abs.inDays < 60) {
    unit = '${abs.inDays} day${abs.inDays == 1 ? '' : 's'}';
  } else {
    return formatDate(value);
  }
  return future ? 'in $unit' : '$unit ago';
}

/// "1 alert", "3 alerts".
String plural(int count, String singular, [String? pluralForm]) =>
    '${formatCount(count)} ${count == 1 ? singular : (pluralForm ?? '${singular}s')}';

/// Display name without the "(demo)" marker, for greetings.
String greetingName(String displayName) =>
    displayName.replaceAll(RegExp(r'\s*\(demo\)\s*'), '').trim();

String formatCount(int value) {
  final s = value.toString();
  final buffer = StringBuffer();
  for (var i = 0; i < s.length; i++) {
    final fromEnd = s.length - i;
    buffer.write(s[i]);
    if (fromEnd > 1 && fromEnd % 3 == 1) buffer.write(',');
  }
  return buffer.toString();
}
