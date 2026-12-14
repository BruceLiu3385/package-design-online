"""Only models returned by the authenticated runtime are selectable."""

PREFERRED_MODEL = 'gpt-6.3-astra'


def select_model(models, saved=None):
    """Keep an explicit available choice. Never synthesize account access."""
    visible = visible_models(models)
    keys = [item['model'] for item in visible]
    if saved in keys:
        return saved
    if PREFERRED_MODEL in keys:
        return PREFERRED_MODEL
    return next((item['model'] for item in visible if item.get('isDefault')),
                keys[0] if keys else None)


def visible_models(models):
    result = []
    seen = set()
    for model in models:
        key = model.get('model') or model.get('id')
        if not isinstance(key, str) or not key or model.get('hidden') or key in seen:
            continue
        result.append({**model, 'model': key})
        seen.add(key)
    return result


async def fetch_models(rpc):
    models = []
    cursors = set()
    cursor = None
    for _ in range(100):
        params = {'includeHidden': False, 'limit': 100}
        if cursor:
            params['cursor'] = cursor
        page = await rpc.request('model/list', params, timeout=20)
        if not isinstance(page, dict) or not isinstance(page.get('data'), list):
            raise RuntimeError('模型列表响应无效')
        models.extend(page['data'])
        cursor = page.get('nextCursor')
        if not cursor:
            return visible_models(models)
        if cursor in cursors:
            raise RuntimeError('模型列表分页异常')
        cursors.add(cursor)
    raise RuntimeError('模型列表分页过多')
