import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';

class NotificationsScreen extends ConsumerStatefulWidget {
  const NotificationsScreen({super.key});

  @override
  ConsumerState<NotificationsScreen> createState() =>
      _NotificationsScreenState();
}

class _NotificationsScreenState extends ConsumerState<NotificationsScreen> {
  bool _unreadOnly = false;

  Future<void> _open(AppNotification n) async {
    final viewer = ref.read(viewerProvider);
    if (viewer == null) return;
    final router = GoRouter.of(context);
    await ref.read(supplyRepositoryProvider).markNotificationRead(viewer, n.id);
    ref.read(dataRevisionProvider.notifier).bump();
    router.go(n.targetRoute);
  }

  Future<void> _markAll() async {
    final viewer = ref.read(viewerProvider);
    if (viewer == null) return;
    await ref.read(supplyRepositoryProvider).markAllNotificationsRead(viewer);
    ref.read(dataRevisionProvider.notifier).bump();
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(notificationsProvider);
    final unread = ref.watch(unreadCountProvider);
    return PageBody(
      children: [
        PageHeader(
          title: 'Notifications',
          subtitle: 'Tap a notification to open the related page.',
          actions: [
            OutlinedButton.icon(
              onPressed: unread == 0 ? null : _markAll,
              icon: const Icon(Icons.done_all),
              label: const Text('Mark all as read'),
            ),
          ],
        ),
        SegmentedButton<bool>(
          segments: [
            const ButtonSegment(value: false, label: Text('All')),
            ButtonSegment(value: true, label: Text('Unread ($unread)')),
          ],
          selected: {_unreadOnly},
          onSelectionChanged: (s) => setState(() => _unreadOnly = s.first),
        ),
        AsyncValueView<List<AppNotification>>(
          value: async,
          onRetry: () => ref.invalidate(notificationsProvider),
          builder: (items) {
            final list = _unreadOnly
                ? items.where((n) => !n.read).toList()
                : items;
            if (list.isEmpty) {
              return EmptyView(
                icon: Icons.notifications_off_outlined,
                title: _unreadOnly
                    ? 'No unread notifications'
                    : 'No notifications',
                message: 'You are all caught up.',
              );
            }
            return Card(
              child: Column(
                children: [
                  for (var i = 0; i < list.length; i++) ...[
                    if (i > 0) const Divider(),
                    ListTile(
                      onTap: () => _open(list[i]),
                      leading: Icon(
                        list[i].read
                            ? Icons.notifications_none
                            : Icons.notifications_active,
                        color: list[i].read
                            ? AppColors.textMuted
                            : AppColors.teal,
                      ),
                      title: Text(
                        list[i].message,
                        style: TextStyle(
                          fontWeight: list[i].read
                              ? FontWeight.w400
                              : FontWeight.w700,
                        ),
                      ),
                      subtitle: Text(
                        '${formatRelative(list[i].createdAt)}${list[i].read ? '' : ' · Unread'}',
                      ),
                      trailing: const Icon(Icons.chevron_right),
                    ),
                  ],
                ],
              ),
            );
          },
        ),
      ],
    );
  }
}
