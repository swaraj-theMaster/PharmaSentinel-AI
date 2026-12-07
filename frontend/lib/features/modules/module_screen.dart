import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../models/models.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/state_views.dart';
import '../documents/documents_views.dart';
import '../operations/dispatch_screen.dart';
import '../regulator/applications_views.dart';
import '../simulation/live_views.dart';
import '../delivery/stock_trace_views.dart';
import '../pharmacy/pharmacy_views.dart';
import 'batch_views.dart';
import 'module_scaffold.dart';
import 'order_views.dart';
import 'oversight_views.dart';
import 'shipment_views.dart';
import 'stock_views.dart';
import '../ledger/ledger_views.dart';
import '../intel/intel_views.dart';
import '../surveillance/investigation_views.dart';
import '../surveillance/surveillance_views.dart';
import '../admin/admin_views.dart';

/// Resolves `/{role}/{module}` to a screen. Modules with a Stage 1 preview
/// show read-only demo records; all others show an honest placeholder.
class ModuleScreen extends StatelessWidget {
  const ModuleScreen({super.key, required this.role, required this.moduleId});

  final UserRole role;
  final String moduleId;

  @override
  Widget build(BuildContext context) {
    final module = roleNavigation[role]!.module(moduleId);
    if (module == null) {
      return Center(
        child: EmptyView(
          icon: Icons.travel_explore,
          title: 'Page not found',
          message: 'This section does not exist in the ${role.label} portal.',
          action: FilledButton(
            onPressed: () => context.go(role.homePath),
            child: const Text('Back to dashboard'),
          ),
        ),
      );
    }
    return _resolve(context, module) ??
        FutureModuleView(
          role: role,
          module: module,
          points: _futurePoints[(role, moduleId)] ?? const [],
        );
  }

  Widget? _resolve(BuildContext context, NavModule m) {
    if (m.id == 'alerts') return AlertsView(module: m, role: role);
    return switch ((role, m.id)) {
      (UserRole.manufacturer, 'batches') => BatchesView(module: m),
      (UserRole.manufacturer, 'dispatch') => DispatchScreen(
        module: m,
        initialBatchId: GoRouterState.of(context).uri.queryParameters['batch'],
      ),
      (UserRole.manufacturer, 'products') => CatalogueView(module: m),
      (UserRole.regulator, 'registry') => RegistryAdminView(module: m),
      (_, 'partners') => TradingPartnersView(module: m, role: role),
      (UserRole.manufacturer, 'documents') => MyDocumentsView(
        module: m,
        role: role,
      ),
      (UserRole.manufacturer, 'transport') => ShipmentsView(
        module: m,
        scope: ShipmentScope.ownProducts,
        liveTracking: true,
        emptyMessage: 'No shipments are carrying your products.',
      ),
      (UserRole.manufacturer, 'history') => ActivityView(module: m),

      (UserRole.warehouse, 'incoming') => ShipmentsView(
        module: m,
        scope: ShipmentScope.incoming,
        receiveRoute: (v) =>
            v.shipment.leg == ShipmentLeg.manufacturerToWarehouse
            ? '/warehouse/incoming/${v.shipment.id}/receive'
            : null,
        operationalNote: 'Working demo: open a shipment to scan its cartons and confirm receipt. Stock is added to your inventory once, on confirmation.',
      ),
      (UserRole.warehouse, 'inventory') => InventoryView(module: m),
      (UserRole.warehouse, 'sensors') => LiveSensorsView(module: m),
      (UserRole.warehouse, 'orders') => OrdersView(
        module: m,
        direction: OrderDirection.sales,
        stage: 2,
        reviewRoute: (o) => '/warehouse/orders/${o.order.id}',
        operationalNote: 'Working demo: open a pending request to see the FEFO recommendation and accept or reject it.',
      ),
      (UserRole.warehouse, 'transport') => TransportRequestsView(
        module: m,
        createdOnAcceptance: true,
      ),
      (UserRole.warehouse, 'shipments') => ShipmentsView(
        module: m,
        scope: ShipmentScope.outgoing,
        liveTracking: true,
      ),
      (UserRole.warehouse, 'history') => ActivityView(module: m),
      (UserRole.warehouse, 'documents') => MyDocumentsView(
        module: m,
        role: role,
      ),

      (UserRole.driver, 'requests') => DriverRequestsView(module: m),
      (UserRole.driver, 'assignments') => DriverAssignmentsView(module: m),
      (UserRole.driver, 'journeys') => DriverJourneyView(module: m),
      (UserRole.driver, 'history') => ShipmentsView(
        module: m,
        scope: ShipmentScope.ownJourneys,
      ),
      (UserRole.driver, 'truck') => TruckView(module: m),
      (UserRole.driver, 'documents') => MyDocumentsView(module: m, role: role),

      (UserRole.distributor, 'catalogue') => ProductsView(module: m),
      (UserRole.distributor, 'orders') => OrdersView(
        module: m,
        direction: OrderDirection.purchases,
        stage: 2,
        newRequestRoute: '/distributor/orders/new',
        operationalNote: 'Working demo: press "New request" to ask a warehouse for stock. Track the truck and scan the cartons in Incoming when it arrives.',
      ),
      (UserRole.distributor, 'incoming') => ShipmentsView(
        module: m,
        scope: ShipmentScope.incoming,
        liveTracking: true,
        receiveRoute: (v) =>
            (v.shipment.leg == ShipmentLeg.warehouseToDistributor ||
                    v.shipment.leg == ShipmentLeg.distributorToPharmacy) &&
                (v.shipment.status == ShipmentStatus.awaitingReceipt ||
                    v.shipment.status == ShipmentStatus.partiallyReceived)
            ? '/distributor/incoming/${v.shipment.id}/receive'
            : null,
        operationalNote: 'Working demo: when a truck has arrived, press "Receive" and scan every carton. Stock becomes yours on confirmation.',
      ),
      (UserRole.distributor, 'sales') => OrdersView(
        module: m,
        direction: OrderDirection.sales,
        stage: 7,
        reviewRoute: (o) => '/distributor/sales/${o.order.id}',
        operationalNote: 'Working demo: open a pending pharmacy request to see the FEFO recommendation and accept (reserve) or reject it.',
      ),
      (UserRole.distributor, 'transport') => TransportRequestsView(
        module: m,
        createdOnAcceptance: true,
      ),
      (UserRole.distributor, 'shipments') => ShipmentsView(
        module: m,
        scope: ShipmentScope.outgoing,
      ),
      (UserRole.distributor, 'inventory') => InventoryView(
        module: m,
        operationalNote: _inventoryNote,
        extra: const [CartonInventoryCard()],
      ),
      (UserRole.distributor, 'history') => ActivityView(module: m),
      (UserRole.distributor, 'documents') => MyDocumentsView(
        module: m,
        role: role,
      ),

      (UserRole.pharmacy, 'catalogue') => ProductsView(module: m),
      (UserRole.pharmacy, 'orders') => OrdersView(
        module: m,
        direction: OrderDirection.purchases,
        stage: 7,
        newRequestRoute: '/pharmacy/orders/new',
        operationalNote: 'Working demo: press "New request" to ask your distributor for stock (whole cartons only).',
      ),
      (UserRole.pharmacy, 'incoming') => ShipmentsView(
        module: m,
        scope: ShipmentScope.incoming,
        liveTracking: true,
        receiveRoute: (v) =>
            (v.shipment.leg == ShipmentLeg.warehouseToDistributor ||
                    v.shipment.leg == ShipmentLeg.distributorToPharmacy) &&
                (v.shipment.status == ShipmentStatus.awaitingReceipt ||
                    v.shipment.status == ShipmentStatus.partiallyReceived)
            ? '/pharmacy/incoming/${v.shipment.id}/receive'
            : null,
        operationalNote: 'Working demo: track your delivery live; when the truck has arrived, press "Receive" and scan every carton.',
        emptyMessage:
            'No deliveries are on the way. Past deliveries are in History.',
      ),
      (UserRole.pharmacy, 'inventory') => InventoryView(
        module: m,
        operationalNote: _inventoryNote,
        extra: const [CartonInventoryCard()],
      ),
      (UserRole.pharmacy, 'patients') => PatientsView(module: m),
      (UserRole.pharmacy, 'prescriptions') => PrescriptionCheckView(module: m),
      (UserRole.pharmacy, 'identity') => IdentityInfoView(module: m),
      (UserRole.pharmacy, 'dispense') => DispenseScreen(
        module: m,
        initialPatientId: GoRouterState.of(context)
            .uri
            .queryParameters['patient'],
      ),
      (UserRole.pharmacy, 'history') => ActivityView(
        module: m,
        extra: const [DispensingCard()],
      ),
      (UserRole.pharmacy, 'documents') => MyDocumentsView(
        module: m,
        role: role,
      ),

      (UserRole.regulator, 'heatmap') => IndiaSurveillanceMapView(module: m),
      (UserRole.regulator, 'surveillance') => SurveillanceCentreView(module: m),
      (UserRole.regulator, 'triage') => TriageView(module: m),
      (UserRole.regulator, 'investigations') => InvestigationsView(module: m),
      (UserRole.regulator, 'reports') => ReportsView(module: m),
      (_, 'regulator-requests') => RegulatorRequestsView(module: m),
      (UserRole.regulator, 'ledger') => BlockchainExplorerView(module: m),
      (UserRole.regulator, 'holds') => QualityHoldsView(
        module: m,
        canDecide: true,
      ),
      (UserRole.regulator, 'transport') => ShipmentsView(
        module: m,
        scope: ShipmentScope.all,
        liveTracking: true,
        liveMap: true,
        operationalNote: 'Working demo: every simulated truck on one map, updated every second (read-only). Open "Track" for a journey\'s details, sensors and events.',
      ),
      (UserRole.regulator, 'sensors') => LiveSensorsView(module: m),
      (UserRole.regulator, 'organizations') => OrganizationsView(module: m),
      (UserRole.regulator, 'documents') => DocumentReviewView(module: m),
      (UserRole.regulator, 'applications') => ApplicationsView(module: m),
      (UserRole.regulator, 'batches') => BatchTraceSearchView(module: m),
      (UserRole.regulator, 'audit') => ActivityView(module: m),
      (UserRole.regulator, 'anomalies') => SurveillanceView(module: m),
      (UserRole.regulator, 'network') => NetworkGraphView(module: m),
      (UserRole.regulator, 'compliance') => ComplianceView(module: m),
      (_, 'compliance') => OwnComplianceView(module: m),
      _ => null,
    };
  }
}

const _inventoryNote =
    'Working demo: stock is derived from the carton records – received cartons appear after you confirm a delivery; held cartons are counted but not usable; tap a carton to see its full lifecycle.';

/// Extra explanation for placeholder modules.
const Map<(UserRole, String), List<String>> _futurePoints = {
  (UserRole.pharmacy, 'dispense'): [
    'Requires a valid fictional prescription and eligible, unexpired stock.',
    'Quantity can never exceed the remaining authorised amount or available units.',
    'Dosage is shown exactly as prescribed – the system never prescribes.',
    'Identity confirmation is simulated: no fingerprint is captured or stored.',
  ],
  (UserRole.pharmacy, 'patients'): [
    'Fictional patients only; a referral ID never replaces a prescription.',
    'Patient identifiers stay off the blockchain and out of supply-chain views.',
  ],
  (UserRole.pharmacy, 'identity'): [
    'A clearly labelled simulation – no camera, sensor or biometric storage.',
  ],
  (UserRole.driver, 'journeys'): [
    'Play, pause, resume, turn left/right at junctions, speed +/- and fast-forward.',
  ],
};
