/// Plain-English form validators shared by all forms.
abstract final class Validators {
  static String? required(String? value, {String field = 'This field'}) {
    if (value == null || value.trim().isEmpty) return '$field is required.';
    return null;
  }

  static String? email(String? value) {
    final v = value?.trim() ?? '';
    if (v.isEmpty) return 'Email is required.';
    final ok = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v);
    return ok ? null : 'Enter a valid email address, e.g. name@example.com.';
  }

  static String? password(String? value) {
    final v = value ?? '';
    if (v.isEmpty) return 'Password is required.';
    if (v.length < 8) return 'Password must be at least 8 characters.';
    return null;
  }

  static String? newPassword(String? value) {
    final base = password(value);
    if (base != null) return base;
    final v = value!;
    if (!RegExp(r'[A-Za-z]').hasMatch(v) || !RegExp(r'\d').hasMatch(v)) {
      return 'Use at least one letter and one number.';
    }
    return null;
  }

  static String? positiveInt(String? value, {String field = 'Value'}) {
    final v = int.tryParse(value?.trim() ?? '');
    if (v == null) return '$field must be a whole number.';
    if (v <= 0) return '$field must be greater than zero.';
    return null;
  }

  static String? phone(String? value) {
    final v = value?.trim() ?? '';
    if (v.isEmpty) return null; // optional
    final digits = v.replaceAll(RegExp(r'[\s\-+()]'), '');
    if (!RegExp(r'^\d{10,13}$').hasMatch(digits)) {
      return 'Enter a 10–13 digit phone number.';
    }
    return null;
  }
}
