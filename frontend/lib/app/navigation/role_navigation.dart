import 'package:flutter/material.dart';

import '../../models/enums.dart';

/// Roadmap milestones from blueprint section 23. Used to tell users honestly
/// when an unimplemented module is planned.
const Map<int, String> milestones = {
  2: 'Operational frontend vertical slices',
  3: 'Firebase / FastAPI foundation and synthetic data',
  4: 'Manufacturer / warehouse batch and document flow',
  5: 'Transactional driver allocation and scan manifests',
  6: 'Shared truck and sensor simulation',
  7: 'Distributor and pharmacy receipt / dispensing',
  8: 'Hyperledger Besu blockchain evidence and integrity verification',
  9: 'Isolation Forest, OCR, NetworkX and compliance',
  10: 'Regulator heatmap, alerts and investigations',
  11: 'Administration, trading partners and reconciliation',
};

/// Stage 0 = planned, but not scheduled in an approved stage yet (for
/// example product catalogue editing, which the Stage 1 roadmap listed under
/// Stage 4 but the approved Stage 4 scope did not include).
String stageLabel(int stage) => stage == 0
    ? 'a later stage (not scheduled yet)'
    : 'Stage $stage – ${milestones[stage] ?? ''}';

/// One section of a role's portal, e.g. `/warehouse/inventory`.
class NavModule {
  const NavModule(
    this.id,
    this.label,
    this.icon, {
    required this.summary,
    required this.stage,
    this.shortLabel,
  });

  /// Route segment after the role prefix (`dashboard`, `batches`, ...).
  final String id;
  final String label;
  final IconData icon;

  /// Plain-English description of what the module does (or will do).
  final String summary;

  /// Roadmap stage in which the full workflow is planned.
  final int stage;

  /// Label for compact navigation bars.
  final String? shortLabel;

  String pathFor(UserRole role) => '/${role.wire}/$id';
}

class NavGroup {
  const NavGroup(this.title, this.modules);
  final String title;
  final List<NavModule> modules;
}

class RoleNavigation {
  const RoleNavigation({
    required this.role,
    required this.primaryIds,
    required this.groups,
  });

  final UserRole role;

  /// Four primary destinations shown in the bottom bar / rail (+ "More").
  final List<String> primaryIds;
  final List<NavGroup> groups;

  Iterable<NavModule> get allModules => groups.expand((g) => g.modules);

  NavModule? module(String id) {
    for (final m in allModules) {
      if (m.id == id) return m;
    }
    return null;
  }

  List<NavModule> get primary => [for (final id in primaryIds) module(id)!];
}

const _home = NavModule(
  'dashboard',
  'Home',
  Icons.space_dashboard_outlined,
  summary: 'Overview of your work today.',
  stage: 2,
);

NavModule _alerts(String summary) => NavModule(
  'alerts',
  'Alerts',
  Icons.notifications_active_outlined,
  summary: summary,
  stage: 10,
);

NavModule _history(String summary) =>
    NavModule('history', 'History', Icons.history, summary: summary, stage: 7);

NavModule _licence(int stage) => NavModule(
  'documents',
  'Licence',
  Icons.badge_outlined,
  summary: 'Upload your sample licence, follow the demo review and replace it if a correction is requested.',
  stage: stage,
);

NavModule _regulatorRequests() => const NavModule(
  'regulator-requests',
  'Regulator requests',
  Icons.mark_email_unread_outlined,
  summary: 'Clarification requests from the demo regulator addressed to you, your answers and decisions shared with you.',
  stage: 10,
);

NavModule _partners() => const NavModule(
  'partners',
  'Trading partners',
  Icons.handshake_outlined,
  shortLabel: 'Partners',
  summary:
      'My facility and the organisations you may trade with: request a relationship, accept or decline requests, '
      'deactivate a link.',
  stage: 11,
);

NavModule _myCompliance() => const NavModule(
  'compliance',
  'My compliance',
  Icons.fact_check_outlined,
  summary: "Your organisation's explainable academic compliance score, evidence coverage and deductions.",
  stage: 9,
);

final Map<UserRole, RoleNavigation> roleNavigation = {
  UserRole.manufacturer: RoleNavigation(
    role: UserRole.manufacturer,
    primaryIds: const ['dashboard', 'batches', 'transport', 'alerts'],
    groups: [
      const NavGroup('Overview', [_home]),
      const NavGroup('Production', [
        NavModule(
          'batches',
          'Batches',
          Icons.inventory_2_outlined,
          summary: 'Create batches with unique carton IDs and QR codes, then dispatch them to a warehouse.',
          stage: 2,
        ),
        NavModule(
          'dispatch',
          'Dispatch',
          Icons.outbox_outlined,
          summary: 'Send sealed cartons from your plant to a linked warehouse. The warehouse scans them to confirm receipt.',
          stage: 2,
        ),
        NavModule(
          'products',
          'Products',
          Icons.medication_outlined,
          summary:
              'Your product catalogue: create, version, activate and retire fictional products (packaging, storage, '
              'shelf life).',
          stage: 11,
        ),
        NavModule(
          'documents',
          'Certificates',
          Icons.verified_user_outlined,
          summary: 'Upload sample GMP certificates and licences, follow the demo review and see the effect on batch creation.',
          stage: 4,
        ),
      ]),
      NavGroup('Distribution', [
        _partners(),
        const NavModule(
          'transport',
          'Transport',
          Icons.local_shipping_outlined,
          summary: 'Every shipment carrying your products, with trucks, drivers and status.',
          stage: 6,
        ),
      ]),
      NavGroup('Records', [
        _alerts(
          'Pending dispatch, expiry, certificate, route, storage and delay alerts for your products.',
        ),
        _history('Search batch movement, dispatches and receipts.'),
        _myCompliance(),
        _regulatorRequests(),
      ]),
    ],
  ),
  UserRole.warehouse: RoleNavigation(
    role: UserRole.warehouse,
    primaryIds: const ['dashboard', 'incoming', 'inventory', 'orders'],
    groups: [
      const NavGroup('Overview', [_home]),
      const NavGroup('Stock', [
        NavModule(
          'incoming',
          'Incoming',
          Icons.move_to_inbox_outlined,
          summary: 'Manufacturer dispatches on the way to you. Scan cartons to confirm receipt or report a discrepancy.',
          stage: 2,
        ),
        NavModule(
          'inventory',
          'Inventory',
          Icons.inventory_outlined,
          summary: 'Stock by product and batch: available, reserved, held and expired, in FEFO order.',
          stage: 7,
        ),
        NavModule(
          'sensors',
          'Sensors',
          Icons.thermostat_outlined,
          summary: 'Simulated temperature and humidity readings compared with product storage limits.',
          stage: 6,
        ),
      ]),
      const NavGroup('Distribution', [
        NavModule(
          'orders',
          'Distributor requests',
          Icons.assignment_outlined,
          shortLabel: 'Requests',
          summary: 'Review distributor requests, reserve FEFO stock and accept, reject or partially fulfil.',
          stage: 2,
        ),
        NavModule(
          'transport',
          'Transport requests',
          Icons.local_shipping_outlined,
          summary: 'Transport requests created when you accept an order, and which driver took which cartons.',
          stage: 2,
        ),
        NavModule(
          'shipments',
          'Outgoing',
          Icons.outbox_outlined,
          summary: 'Trucks that have collected stock from you.',
          stage: 6,
        ),
      ]),
      NavGroup('Records', [
        _alerts(
          'Storage, expiry, mismatch, allocation, delay and route alerts.',
        ),
        _history(
          'Incoming and outgoing movements with drivers, trucks and scan state.',
        ),
        _licence(4),
        _partners(),
        _myCompliance(),
        _regulatorRequests(),
      ]),
    ],
  ),
  UserRole.driver: RoleNavigation(
    role: UserRole.driver,
    primaryIds: const ['dashboard', 'requests', 'journeys', 'history'],
    groups: [
      const NavGroup('Overview', [_home]),
      const NavGroup('Work', [
        NavModule(
          'requests',
          'Requests',
          Icons.campaign_outlined,
          summary: 'Open transport requests. The first driver to accept gets up to their truck capacity (FIFO).',
          stage: 2,
        ),
        NavModule(
          'assignments',
          'Assignments',
          Icons.fact_check_outlined,
          summary: 'Your assigned manifest: which cartons to collect, from where, to where.',
          stage: 2,
        ),
        NavModule(
          'journeys',
          'Pickup / Drive',
          Icons.route_outlined,
          shortLabel: 'Journey',
          summary: 'Drive the shared truck simulation: play, pause, turn, speed and fast-forward.',
          stage: 6,
        ),
      ]),
      NavGroup('Records', [
        _history('Completed and disputed journeys.'),
        _regulatorRequests(),
        const NavModule(
          'truck',
          'My truck',
          Icons.local_shipping_outlined,
          summary: 'Truck registration, type and capacity in standardized cartons; availability toggle.',
          stage: 5,
        ),
        _alerts('Alerts linked to your journeys.'),
        _licence(4),
      ]),
    ],
  ),
  UserRole.distributor: RoleNavigation(
    role: UserRole.distributor,
    primaryIds: const ['dashboard', 'orders', 'shipments', 'inventory'],
    groups: [
      const NavGroup('Overview', [_home]),
      const NavGroup('Buying', [
        NavModule(
          'catalogue',
          'Catalogue',
          Icons.storefront_outlined,
          summary: 'Browse warehouse offers by product and choose a supplier.',
          stage: 7,
        ),
        NavModule(
          'orders',
          'Purchase orders',
          Icons.shopping_cart_outlined,
          shortLabel: 'Orders',
          summary:
              'Request stock from a linked warehouse and follow each request.',
          stage: 2,
        ),
        NavModule(
          'incoming',
          'Incoming',
          Icons.move_to_inbox_outlined,
          summary: 'Trucks on the way to you. Track them or scan cartons to confirm receipt.',
          stage: 7,
        ),
      ]),
      const NavGroup('Selling', [
        NavModule(
          'sales',
          'Pharmacy requests',
          Icons.assignment_outlined,
          summary: 'Accept or reject pharmacy requests and reserve FEFO stock.',
          stage: 7,
        ),
        NavModule(
          'transport',
          'Transport',
          Icons.local_shipping_outlined,
          summary: 'Broadcast transport requests and watch allocations.',
          stage: 5,
        ),
        NavModule(
          'shipments',
          'Shipments',
          Icons.outbox_outlined,
          summary: 'All shipments to and from your depot.',
          stage: 6,
        ),
      ]),
      NavGroup('Stock & records', [
        const NavModule(
          'inventory',
          'Inventory',
          Icons.inventory_outlined,
          summary: 'Available, reserved, held and expired stock by batch in FEFO order.',
          stage: 7,
        ),
        _alerts('Expiry, delivery, mismatch, sensor and review alerts.'),
        _history('Incoming and outgoing history.'),
        _licence(4),
        _partners(),
        _myCompliance(),
        _regulatorRequests(),
      ]),
    ],
  ),
  UserRole.pharmacy: RoleNavigation(
    role: UserRole.pharmacy,
    primaryIds: const ['dashboard', 'orders', 'dispense', 'inventory'],
    groups: [
      const NavGroup('Overview', [_home]),
      const NavGroup('Buying', [
        NavModule(
          'catalogue',
          'Catalogue',
          Icons.storefront_outlined,
          summary: 'Search products and distributors.',
          stage: 7,
        ),
        NavModule(
          'orders',
          'Orders',
          Icons.shopping_cart_outlined,
          summary: 'Requests you placed with distributors and their status.',
          stage: 7,
        ),
        NavModule(
          'incoming',
          'Incoming',
          Icons.move_to_inbox_outlined,
          summary: 'Deliveries on the way. Scan cartons to confirm receipt.',
          stage: 7,
        ),
      ]),
      const NavGroup('Dispensing', [
        NavModule(
          'dispense',
          'Verify & dispense',
          Icons.medical_services_outlined,
          shortLabel: 'Dispense',
          summary: 'Dispense against a fictional prescription checked in the synthetic registry – the dose text is never changed.',
          stage: 7,
        ),
        NavModule(
          'patients',
          'Patients',
          Icons.person_search_outlined,
          summary: 'Fictional patient records with referral and prescription references.',
          stage: 7,
        ),
        NavModule(
          'prescriptions',
          'Prescriptions',
          Icons.description_outlined,
          summary: 'Check a fictional prescription: patient, product, validity and remaining quantity.',
          stage: 7,
        ),
        NavModule(
          'identity',
          'Identity check',
          Icons.fingerprint,
          summary: 'Simulated fingerprint confirmation. No biometric data is captured or stored.',
          stage: 7,
        ),
      ]),
      NavGroup('Stock & records', [
        const NavModule(
          'inventory',
          'Inventory',
          Icons.inventory_outlined,
          summary: 'Stock by batch with quantity, expiry and status.',
          stage: 7,
        ),
        _alerts('Expiry, stock, mismatch, prescription and delivery alerts.'),
        _history(
          'Deliveries received and dispensing history (privacy-restricted).',
        ),
        _licence(4),
        _partners(),
        _myCompliance(),
        _regulatorRequests(),
      ]),
    ],
  ),
  UserRole.regulator: RoleNavigation(
    role: UserRole.regulator,
    primaryIds: const ['dashboard', 'alerts', 'heatmap', 'transport'],
    groups: [
      const NavGroup('Overview', [_home]),
      const NavGroup('Surveillance', [
        NavModule(
          'surveillance',
          'Surveillance centre',
          Icons.dashboard_customize_outlined,
          shortLabel: 'Centre',
          summary: 'National overview of organisations, shipments, alerts, findings, cases and holds – each card opens the records.',
          stage: 10,
        ),
        NavModule(
          'alerts',
          'Live alerts',
          Icons.notifications_active_outlined,
          shortLabel: 'Alerts',
          summary:
              'Every alert in the demo network. Acknowledge or start a review.',
          stage: 10,
        ),
        NavModule(
          'triage',
          'Alerts & findings triage',
          Icons.fact_check_outlined,
          shortLabel: 'Triage',
          summary: 'Review existing alerts and Stage 9 findings in one place: assign, note, link evidence, open a case.',
          stage: 10,
        ),
        NavModule(
          'heatmap',
          'India map',
          Icons.map_outlined,
          shortLabel: 'Map',
          summary: 'Offline India state / UT map of recorded review activity (operational demo or isolated synthetic research). No data is not zero risk.',
          stage: 10,
        ),
        NavModule(
          'transport',
          'Transport monitor',
          Icons.local_shipping_outlined,
          shortLabel: 'Monitor',
          summary: 'Active trucks, shipment progress and route events.',
          stage: 6,
        ),
        NavModule(
          'sensors',
          'IoT sensors',
          Icons.sensors_outlined,
          summary: 'Storage and transport readings, limits, excursions and stale devices.',
          stage: 6,
        ),
        NavModule(
          'holds',
          'Quality holds',
          Icons.gpp_maybe_outlined,
          shortLabel: 'Holds',
          summary: 'Cartons on the simulated quality hold after a storage excursion or reported damage. Record a demo decision.',
          stage: 7,
        ),
      ]),
      const NavGroup('Entities', [
        NavModule(
          'organizations',
          'Organisations',
          Icons.apartment_outlined,
          summary: 'All demo entities with certificates, risk and history.',
          stage: 10,
        ),
        NavModule(
          'documents',
          'Document review',
          Icons.rule_folder_outlined,
          summary: 'Review uploaded sample documents: accept for demo, request a correction or reject. The automatic OCR compares each file with the synthetic registry (never a verification).',
          stage: 4,
        ),
        NavModule(
          'applications',
          'Account applications',
          Icons.how_to_reg_outlined,
          shortLabel: 'Applications',
          summary: 'New account applications: review the details and documents, then approve, request a correction or reject.',
          stage: 4,
        ),
        NavModule(
          'partners',
          'Trading relationships',
          Icons.handshake_outlined,
          shortLabel: 'Partners',
          summary: 'Authorise or reject agreed trading relationships, see every link and its history, deactivate links.',
          stage: 11,
        ),
        NavModule(
          'registry',
          'Synthetic registry',
          Icons.menu_book_outlined,
          summary: 'Fictional registry entries used by the OCR comparison: create, revise, withdraw, download samples.',
          stage: 11,
        ),
        NavModule(
          'batches',
          'Batch trace',
          Icons.qr_code_2_outlined,
          summary:
              'Trace a batch from creation through every transfer and receipt.',
          stage: 8,
        ),
      ]),
      const NavGroup('Intelligence', [
        NavModule(
          'anomalies',
          'AI anomalies',
          Icons.auto_graph_outlined,
          summary: 'Isolation Forest findings, explanations, model evaluation and human review status.',
          stage: 9,
        ),
        NavModule(
          'network',
          'Network graph',
          Icons.share_outlined,
          summary: 'NetworkX relationships between organisations. Flags are not proof of misconduct.',
          stage: 9,
        ),
        NavModule(
          'compliance',
          'Compliance',
          Icons.fact_check_outlined,
          summary: 'Explainable academic compliance scores with evidence coverage, deductions and priority flags.',
          stage: 9,
        ),
        NavModule(
          'ledger',
          'Blockchain explorer',
          Icons.link_outlined,
          shortLabel: 'Ledger',
          summary: 'Real lifecycle evidence on the local Hyperledger Besu network: status, transactions, blocks, timelines and integrity checks.',
          stage: 8,
        ),
      ]),
      const NavGroup('Cases & reports', [
        NavModule(
          'investigations',
          'Investigations',
          Icons.gavel_outlined,
          summary: 'Cases with evidence snapshots, clarification requests and simulated demo decisions (hold / release).',
          stage: 10,
        ),
        NavModule(
          'audit',
          'Audit log',
          Icons.receipt_long_outlined,
          summary: 'Read-only record of actions across the network.',
          stage: 10,
        ),
        NavModule(
          'reports',
          'Reports',
          Icons.summarize_outlined,
          summary: 'State, alert, compliance, investigation, hold and blockchain-integrity reports as CSV or PDF (academic demo).',
          stage: 10,
        ),
      ]),
    ],
  ),
};
