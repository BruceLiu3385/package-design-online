import unittest
from unittest.mock import AsyncMock, patch

from app import preferences
from app.model_catalog import fetch_models, select_model


class ModelSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_preferred_model_can_be_on_a_later_page(self):
        rpc = AsyncMock()
        rpc.request.side_effect = [
            {'data': [{'model': 'gpt-6.2-sol', 'isDefault': True}], 'nextCursor': 'p2'},
            {'data': [{'id': 'gpt-6.3-astra'}, {'model': 'gpt-6.2-sol'}]},
        ]
        models = await fetch_models(rpc)
        self.assertEqual(rpc.request.call_args.args[1]['cursor'], 'p2')
        self.assertEqual(len(models), 2)
        with patch.object(preferences.s, 'query', return_value=None):
            self.assertEqual(preferences.read('new', models)['model'], 'gpt-6.3-astra')
        saved = {'value': '{"model":"gpt-6.2-sol","effort":"medium"}'}
        with patch.object(preferences.s, 'query', return_value=saved):
            choice = preferences.read('existing', models)
            self.assertEqual((choice['model'], choice['effort']), ('gpt-6.2-sol', 'medium'))
            self.assertEqual(preferences.read('existing', models[1:])['model'], 'gpt-6.3-astra')

    def test_hidden_and_missing_models_do_not_create_access(self):
        hidden = {'model': 'gpt-6.3-astra', 'hidden': True}
        models = [hidden, {'model': 'older'}, {'model': 'recommended', 'isDefault': True}]
        self.assertEqual(select_model(models, 'gpt-6.3-astra'), 'recommended')
        self.assertEqual(select_model(models[:2]), 'older')
        self.assertIsNone(select_model([hidden]))
        with patch.object(preferences.s, 'query', return_value=None):
            with self.assertRaises(ValueError):
                preferences.save('user', {'model': 'gpt-6.3-astra'}, models)
