import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.studio import Studio


class QuotaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.studio = Studio()
        self.studio.connected = True
        self.studio.accounts.observe_current = lambda: None
        self.studio.rpc.request = AsyncMock(return_value={'rateLimits': {'primary': {'usedPercent': 25}}})

    async def test_manual_refresh_is_throttled_and_concurrent_reads_are_coalesced(self):
        with patch('app.studio.time.time', return_value=1000):
            self.studio.limits_refreshed = 990
            await self.studio.refresh_limits()
            self.studio.rpc.request.assert_not_awaited()
            await asyncio.gather(*(self.studio.refresh_limits(force=True) for _ in range(3)))
            self.studio.rpc.request.assert_awaited_once()
            self.assertEqual(self.studio.status()['limits_refreshed'], 1000)
            self.assertEqual(self.studio.status()['limits']['rateLimits']['primary']['usedPercent'], 25)

    async def test_missing_or_failed_quota_is_not_full_or_empty_credit(self):
        self.studio.rpc.request.side_effect = RuntimeError('unavailable')
        await self.studio.refresh_limits(force=True)
        self.assertIsNone(self.studio.status()['limits'])
        self.assertIsNone(self.studio.status()['limits_refreshed'])

    async def test_single_bucket_notification_preserves_other_model_limits(self):
        normal = {'limitId': 'codex', 'primary': {'usedPercent': 25}}
        spark = {'limitId': 'codex_bengalfox', 'primary': {'usedPercent': 90}}
        self.studio.limits = {'rateLimits': normal}
        await self.studio.on_message({'method': 'account/rateLimits/updated', 'params': {'rateLimits': spark}})
        buckets = self.studio.status()['limits']['rateLimitsByLimitId']
        self.assertEqual(buckets['codex'], normal)
        self.assertEqual(buckets['codex_bengalfox'], spark)
        updated = {**normal, 'primary': {'usedPercent': 40}}
        await self.studio.on_message({'method': 'account/rateLimits/updated', 'params': {'rateLimits': updated}})
        self.assertEqual(self.studio.limits['rateLimitsByLimitId']['codex'], updated)
        self.assertEqual(self.studio.limits['rateLimitsByLimitId']['codex_bengalfox'], spark)

    async def test_status_route_forwards_refresh_flag(self):
        from app import main
        from types import SimpleNamespace
        request=SimpleNamespace(state=SimpleNamespace(user={'id':'owner','role':'admin','account_id':None}))
        with patch.object(main.studio, 'refresh_limits', new=AsyncMock()) as refresh,patch.object(main.user_runtimes,'get',new=AsyncMock(return_value=main.studio)):
            await main.status(request,refresh_limits=True)
            refresh.assert_awaited_once_with(force=True)

    async def test_partial_window_event_preserves_weekly_window_until_explicit_null(self):
        weekly = {'usedPercent': 40, 'windowDurationMins': 10080}
        self.studio.limits = {'rateLimits': {'limitId': 'codex', 'secondary': weekly}}
        await self.studio.on_message({'method': 'account/rateLimits/updated', 'params': {
            'rateLimits': {'limitId': 'codex', 'primary': {'usedPercent': 20}}}})
        self.assertEqual(self.studio.limits['rateLimitsByLimitId']['codex']['secondary'], weekly)
        await self.studio.on_message({'method': 'account/rateLimits/updated', 'params': {
            'rateLimitsByLimitId': {'codex': {'secondary': None}}}})
        self.assertIsNone(self.studio.limits['rateLimitsByLimitId']['codex']['secondary'])
