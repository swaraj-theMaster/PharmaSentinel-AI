import 'enums.dart';

/// Blueprint collection `users`. No password field – credentials belong to the
/// auth provider (mock in Stage 1, Firebase Auth later).
class AppUser {
  const AppUser({
    required this.uid,
    required this.role,
    required this.displayName,
    required this.email,
    required this.status,
    this.organizationId,
    this.driverId,
    this.phone,
    this.isDemoAccount = false,
  });

  final String uid;
  final UserRole role;
  final String displayName;
  final String email;
  final AccountStatus status;
  final String? organizationId;
  final String? driverId;
  final String? phone;
  final bool isDemoAccount;

  AppUser copyWith({String? displayName, String? phone}) => AppUser(
    uid: uid,
    role: role,
    displayName: displayName ?? this.displayName,
    email: email,
    status: status,
    organizationId: organizationId,
    driverId: driverId,
    phone: phone ?? this.phone,
    isDemoAccount: isDemoAccount,
  );
}

/// The identity used to scope every repository query (own organisation,
/// own driver record, or regulator-wide).
class Viewer {
  const Viewer({
    required this.uid,
    required this.role,
    this.organizationId,
    this.driverId,
  });

  factory Viewer.fromUser(AppUser user) => Viewer(
    uid: user.uid,
    role: user.role,
    organizationId: user.organizationId,
    driverId: user.driverId,
  );

  final String uid;
  final UserRole role;
  final String? organizationId;
  final String? driverId;

  bool get isRegulator => role == UserRole.regulator;
}

/// Blueprint collection `organizations`.
class Organization {
  const Organization({
    required this.id,
    required this.name,
    required this.type,
    required this.registrationRef,
    required this.stateCode,
    required this.city,
    required this.status,
  });

  final String id;
  final String name;
  final UserRole type;
  final String registrationRef;
  final String stateCode;
  final String city;
  final AccountStatus status;
}

/// Blueprint collection `facilities`.
class Facility {
  const Facility({
    required this.id,
    required this.organizationId,
    required this.name,
    required this.stateCode,
    required this.city,
    required this.capacityCartons,
  });

  final String id;
  final String organizationId;
  final String name;
  final String stateCode;
  final String city;
  final int capacityCartons;
}

/// Blueprint collection `drivers`.
class Driver {
  const Driver({
    required this.id,
    required this.userId,
    required this.displayName,
    required this.demoLicenseRef,
    required this.verificationStatus,
    required this.available,
    this.truckId,
  });

  final String id;
  final String? userId;
  final String displayName;
  final String demoLicenseRef;
  final DocumentStatus verificationStatus;
  final bool available;
  final String? truckId;

  Driver copyWith({bool? available}) => Driver(
    id: id,
    userId: userId,
    displayName: displayName,
    demoLicenseRef: demoLicenseRef,
    verificationStatus: verificationStatus,
    available: available ?? this.available,
    truckId: truckId,
  );
}

/// Blueprint collection `trucks`. Capacity is in standardized cartons.
class Truck {
  const Truck({
    required this.id,
    required this.driverId,
    required this.registrationNo,
    required this.vehicleType,
    required this.capacityCartons,
    required this.available,
    this.activeShipmentId,
    this.refrigerated = false,
  });

  final String id;
  final String driverId;
  final String registrationNo;
  final String vehicleType;
  final int capacityCartons;
  final bool available;
  final String? activeShipmentId;

  /// Can carry cold-chain (2–8 °C) products.
  final bool refrigerated;

  /// Returns a copy. Pass `clearActiveShipment: true` to free the truck.
  Truck copyWith({
    bool? available,
    String? activeShipmentId,
    bool clearActiveShipment = false,
  }) => Truck(
    id: id,
    driverId: driverId,
    registrationNo: registrationNo,
    vehicleType: vehicleType,
    capacityCartons: capacityCartons,
    available: available ?? this.available,
    activeShipmentId: clearActiveShipment
        ? null
        : (activeShipmentId ?? this.activeShipmentId),
    refrigerated: refrigerated,
  );
}

/// Indian state code → name for the states used in the demo data.
const Map<String, String> indianStateNames = {
  'MH': 'Maharashtra',
  'KA': 'Karnataka',
  'GJ': 'Gujarat',
  'TN': 'Tamil Nadu',
  'DL': 'Delhi',
};
