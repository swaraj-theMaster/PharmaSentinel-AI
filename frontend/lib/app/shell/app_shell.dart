import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/brand.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../navigation/role_navigation.dart';
import '../route_guard.dart';
import '../router.dart';

IconData roleIcon(UserRole role) => switch (role) {
  UserRole.manufacturer => Icons.factory_outlined,
  UserRole.warehouse => Icons.warehouse_outlined,
  UserRole.driver => Icons.local_shipping_outlined,
  UserRole.distributor => Icons.hub_outlined,
  UserRole.pharmacy => Icons.local_pharmacy_outlined,
  UserRole.regulator => Icons.policy_outlined,
};

/// Signs out after confirmation and returns to the welcome screen.
Future<void> confirmAndSignOut(BuildContext context, WidgetRef ref) async {
  final ok = await showConfirmDialog(
    context,
    title: 'Sign out?',
    message: 'You will return to the welcome screen. Demo data stays as it is.',
    confirmLabel: 'Sign out',
  );
  if (!ok) return;
  final router = ref.read(routerProvider);
  await ref.read(sessionProvider.notifier).signOut();
  router.go(Routes.welcome);
}

/// Responsive shell (blueprint section 13):
/// < 600 px bottom navigation + More, 600–1023 navigation rail,
/// ≥ 1024 desktop sidebar with all sections grouped.
class AppShell extends ConsumerWidget {
  const AppShell({super.key, required this.location, required this.child});

  final String location;
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    if (user == null) return child; // Router redirects immediately.
    final nav = roleNavigation[user.role]!;

    final segments = Uri.parse(location).pathSegments;
    final inOwnPortal = segments.isNotEmpty && segments.first == user.role.wire;
    final currentId = inOwnPortal
        ? (segments.length > 1 ? segments[1] : 'dashboard')
        : null;
    final current = currentId == null ? null : nav.module(currentId);
    final title = current?.label ?? _commonTitle(location);
    final primaryIndex = current == null
        ? -1
        : nav.primaryIds.indexOf(current.id);

    void goTo(NavModule m) => context.go(m.pathFor(user.role));
    void openMore() => _showMoreSheet(context, ref, nav, current?.id);

    final body = Column(
      children: [
        const DemoBanner(),
        Expanded(child: child),
      ],
    );

    switch (context.screenSize) {
      case ScreenSize.compact:
        return Scaffold(
          appBar: _topBar(context, ref, title),
          body: body,
          bottomNavigationBar: NavigationBar(
            selectedIndex: primaryIndex >= 0 ? primaryIndex : 4,
            labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
            onDestinationSelected: (i) =>
                i < 4 ? goTo(nav.primary[i]) : openMore(),
            destinations: [
              for (final m in nav.primary)
                NavigationDestination(
                  icon: Icon(m.icon),
                  label: m.shortLabel ?? m.label,
                ),
              const NavigationDestination(
                icon: Icon(Icons.menu),
                label: 'More',
              ),
            ],
          ),
        );
      case ScreenSize.medium:
        return Scaffold(
          appBar: _topBar(context, ref, title),
          body: Row(
            children: [
              NavigationRail(
                selectedIndex: primaryIndex >= 0 ? primaryIndex : null,
                labelType: NavigationRailLabelType.all,
                onDestinationSelected: (i) =>
                    i < 4 ? goTo(nav.primary[i]) : openMore(),
                destinations: [
                  for (final m in nav.primary)
                    NavigationRailDestination(
                      icon: Icon(m.icon),
                      label: Text(m.shortLabel ?? m.label),
                    ),
                  const NavigationRailDestination(
                    icon: Icon(Icons.menu),
                    label: Text('More'),
                  ),
                ],
              ),
              const VerticalDivider(width: 1),
              Expanded(child: body),
            ],
          ),
        );
      case ScreenSize.expanded:
        return Scaffold(
          body: Row(
            children: [
              _Sidebar(user: user, nav: nav, currentId: current?.id),
              Expanded(
                child: Column(
                  children: [
                    _DesktopTopBar(title: title, user: user),
                    Expanded(child: body),
                  ],
                ),
              ),
            ],
          ),
        );
    }
  }

  static String _commonTitle(String location) => switch (location) {
    Routes.profile => 'Profile',
    Routes.settings => 'Settings',
    Routes.notifications => 'Notifications',
    Routes.forbidden => 'Access denied',
    _ => 'PharmaSentinel AI',
  };

  PreferredSizeWidget _topBar(
    BuildContext context,
    WidgetRef ref,
    String title,
  ) {
    return AppBar(
      titleSpacing: Gap.lg,
      title: Row(
        children: [
          const BrandMark(size: 30),
          const SizedBox(width: Gap.md),
          Expanded(child: Text(title, overflow: TextOverflow.ellipsis)),
        ],
      ),
      actions: const [
        _RefreshButton(),
        _NotificationsButton(),
        _AccountMenu(),
        SizedBox(width: Gap.sm),
      ],
      bottom: const PreferredSize(
        preferredSize: Size.fromHeight(1),
        child: Divider(height: 1),
      ),
    );
  }

  void _showMoreSheet(
    BuildContext context,
    WidgetRef ref,
    RoleNavigation nav,
    String? currentId,
  ) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      constraints: BoxConstraints(
        maxHeight: MediaQuery.sizeOf(context).height * 0.85,
        maxWidth: 640,
      ),
      builder: (sheetContext) {
        void go(String path) {
          Navigator.of(sheetContext).pop();
          context.go(path);
        }

        return ListView(
          padding: const EdgeInsets.only(bottom: Gap.xl),
          children: [
            for (final g in nav.groups) ...[
              _GroupHeading(g.title),
              for (final m in g.modules)
                ListTile(
                  leading: Icon(m.icon),
                  title: Text(m.label),
                  selected: m.id == currentId,
                  onTap: () => go(m.pathFor(nav.role)),
                ),
            ],
            const Divider(),
            const _GroupHeading('Account'),
            ListTile(
              leading: const Icon(Icons.person_outline),
              title: const Text('Profile'),
              onTap: () => go(Routes.profile),
            ),
            ListTile(
              leading: const Icon(Icons.notifications_none),
              title: const Text('Notifications'),
              onTap: () => go(Routes.notifications),
            ),
            ListTile(
              leading: const Icon(Icons.settings_outlined),
              title: const Text('Settings'),
              onTap: () => go(Routes.settings),
            ),
            ListTile(
              leading: const Icon(Icons.logout),
              title: const Text('Sign out'),
              onTap: () {
                Navigator.of(sheetContext).pop();
                confirmAndSignOut(context, ref);
              },
            ),
          ],
        );
      },
    );
  }
}

class _GroupHeading extends StatelessWidget {
  const _GroupHeading(this.text, {this.light = false});
  final String text;
  final bool light;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(Gap.lg, Gap.lg, Gap.lg, Gap.xs),
    child: Text(
      text.toUpperCase(),
      style: TextStyle(
        fontSize: 11.5,
        letterSpacing: 0.8,
        fontWeight: FontWeight.w700,
        color: light ? const Color(0xFF8FA6C1) : AppColors.textMuted,
      ),
    ),
  );
}

class _Sidebar extends ConsumerWidget {
  const _Sidebar({required this.user, required this.nav, this.currentId});
  final AppUser user;
  final RoleNavigation nav;
  final String? currentId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Container(
      width: 264,
      color: AppColors.navy,
      child: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Padding(
              padding: EdgeInsets.fromLTRB(Gap.lg, Gap.xl, Gap.lg, Gap.md),
              child: BrandWordmark(light: true, markSize: 36),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: Gap.lg),
              child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 8,
                ),
                decoration: BoxDecoration(
                  color: AppColors.navyDark,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  children: [
                    Icon(roleIcon(user.role), color: AppColors.teal, size: 18),
                    const SizedBox(width: Gap.sm),
                    Expanded(
                      child: Text(
                        user.role.label,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: AppColors.white,
                          fontWeight: FontWeight.w600,
                          fontSize: 13,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            Expanded(
              child: ListView(
                padding: const EdgeInsets.only(bottom: Gap.lg),
                children: [
                  for (final g in nav.groups) ...[
                    _GroupHeading(g.title, light: true),
                    for (final m in g.modules)
                      _SidebarItem(
                        module: m,
                        selected: m.id == currentId,
                        onTap: () => context.go(m.pathFor(user.role)),
                      ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _SidebarItem extends StatelessWidget {
  const _SidebarItem({
    required this.module,
    required this.selected,
    required this.onTap,
  });
  final NavModule module;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: Gap.sm, vertical: 1),
      child: Material(
        color: selected
            ? AppColors.teal.withValues(alpha: 0.22)
            : Colors.transparent,
        borderRadius: BorderRadius.circular(10),
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: onTap,
          child: Semantics(
            selected: selected,
            button: true,
            child: Container(
              constraints: const BoxConstraints(minHeight: 44),
              padding: const EdgeInsets.symmetric(horizontal: Gap.md),
              child: Row(
                children: [
                  Icon(
                    module.icon,
                    size: 20,
                    color: selected ? AppColors.teal : const Color(0xFFB6C6D9),
                  ),
                  const SizedBox(width: Gap.md),
                  Expanded(
                    child: Text(
                      module.label,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        color: selected
                            ? AppColors.white
                            : const Color(0xFFD6E0EB),
                        fontWeight: selected
                            ? FontWeight.w700
                            : FontWeight.w500,
                        fontSize: 14,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _DesktopTopBar extends ConsumerWidget {
  const _DesktopTopBar({required this.title, required this.user});
  final String title;
  final AppUser user;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Material(
      color: AppColors.white,
      child: Container(
        height: 64,
        padding: const EdgeInsets.symmetric(horizontal: Gap.xl),
        decoration: const BoxDecoration(
          border: Border(bottom: BorderSide(color: AppColors.border)),
        ),
        child: Row(
          children: [
            Expanded(
              child: Text(
                title,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.titleLarge,
              ),
            ),
            const _RefreshButton(),
            const _NotificationsButton(),
            const SizedBox(width: Gap.sm),
            const _AccountMenu(showName: true),
          ],
        ),
      ),
    );
  }
}

/// API mode only: fetch the shared data again now (it also refreshes
/// automatically every few seconds – periodic polling, not live push).
class _RefreshButton extends ConsumerWidget {
  const _RefreshButton();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!ref.watch(appConfigProvider).isApi) return const SizedBox.shrink();
    final last = ref.watch(liveSyncProvider);
    final when = last == null
        ? ''
        : ' (last refreshed ${last.hour.toString().padLeft(2, '0')}:'
              '${last.minute.toString().padLeft(2, '0')}:'
              '${last.second.toString().padLeft(2, '0')})';
    return IconButton(
      key: const ValueKey('refresh-shared-data'),
      tooltip: 'Refresh shared data$when',
      onPressed: () => ref.read(liveSyncProvider.notifier).refreshNow(),
      icon: const Icon(Icons.sync),
    );
  }
}

class _NotificationsButton extends ConsumerWidget {
  const _NotificationsButton();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final unread = ref.watch(unreadCountProvider);
    return IconButton(
      tooltip: unread == 0 ? 'Notifications' : 'Notifications, $unread unread',
      onPressed: () => context.go(Routes.notifications),
      icon: Badge(
        isLabelVisible: unread > 0,
        label: Text('$unread'),
        backgroundColor: AppColors.danger,
        child: const Icon(Icons.notifications_none),
      ),
    );
  }
}

enum _AccountAction { profile, settings, signOut }

class _AccountMenu extends ConsumerWidget {
  const _AccountMenu({this.showName = false});
  final bool showName;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    if (user == null) return const SizedBox.shrink();
    final initials = user.displayName
        .split(' ')
        .where((p) => p.isNotEmpty && p[0] != '(')
        .take(2)
        .map((p) => p[0].toUpperCase())
        .join();
    final avatar = CircleAvatar(
      radius: 17,
      backgroundColor: AppColors.tealLight,
      child: Text(
        initials,
        style: const TextStyle(
          color: AppColors.navy,
          fontWeight: FontWeight.w700,
          fontSize: 13,
        ),
      ),
    );
    return PopupMenuButton<_AccountAction>(
      tooltip: 'Account menu',
      position: PopupMenuPosition.under,
      onSelected: (a) => switch (a) {
        _AccountAction.profile => context.go(Routes.profile),
        _AccountAction.settings => context.go(Routes.settings),
        _AccountAction.signOut => confirmAndSignOut(context, ref),
      },
      itemBuilder: (_) => [
        PopupMenuItem(
          enabled: false,
          child: Text(
            '${user.displayName}\n${user.email}',
            style: const TextStyle(fontSize: 13, color: AppColors.textMuted),
          ),
        ),
        const PopupMenuDivider(),
        const PopupMenuItem(
          value: _AccountAction.profile,
          child: ListTile(
            leading: Icon(Icons.person_outline),
            title: Text('Profile'),
          ),
        ),
        const PopupMenuItem(
          value: _AccountAction.settings,
          child: ListTile(
            leading: Icon(Icons.settings_outlined),
            title: Text('Settings'),
          ),
        ),
        const PopupMenuItem(
          value: _AccountAction.signOut,
          child: ListTile(leading: Icon(Icons.logout), title: Text('Sign out')),
        ),
      ],
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 6),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            avatar,
            if (showName) ...[
              const SizedBox(width: Gap.sm),
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 200),
                child: Text(
                  user.displayName,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
              ),
              const Icon(Icons.expand_more, size: 20),
            ],
          ],
        ),
      ),
    );
  }
}
