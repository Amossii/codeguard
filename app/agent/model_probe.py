"""有界模型探测：复用任务配置及受控出口，不保存凭据或上游响应。"""

import asyncio
import json
import os
import re
import time
from urllib.parse import urlsplit

import httpx

from app.agent.model_settings import ModelSettings, capture_runtime


# 输入默认或临时配置；输出规范模型地址和私有密钥，不猜测未知 Provider 的协议。
def resolve_probe(settings, *, require_credential=True):
    if settings:
        selected = ModelSettings.model_validate(settings)
        key = selected.credential() if require_credential else os.environ.get(selected.env_key, '')
        return selected.model_dump(), key
    runtime = capture_runtime()
    config = runtime['config']
    provider_id, separator, model = config.get('model', '').partition('/')
    if not separator or not model:
        raise ValueError('OpenCode 未显式指定 model，无法确定要测试的模型')
    provider = config.get('provider', {}).get(provider_id, {})
    defaults = {
        'deepseek': ('https://api.deepseek.com', 'openai-compatible', 'DEEPSEEK_API_KEY'),
        'openai': ('https://api.openai.com/v1', 'openai-responses', 'OPENAI_API_KEY'),
        'anthropic': ('https://api.anthropic.com/v1', 'anthropic', 'ANTHROPIC_API_KEY'),
    }
    base, protocol, env_key = defaults.get(provider_id, ('', '', ''))
    packages = {'@ai-sdk/openai-compatible': 'openai-compatible', '@ai-sdk/openai': 'openai-responses',
                '@ai-sdk/anthropic': 'anthropic'}
    protocol = packages.get(provider.get('npm'), protocol)
    options = provider.get('options', {})
    base = options.get('baseURL', base)
    key = options.get('apiKey', '')
    if isinstance(key, str):
        key = re.sub(r'\{env:([A-Za-z_][A-Za-z0-9_]*)\}', lambda match: os.environ.get(match[1], ''), key)
    auth = (runtime.get('auth') or {}).get(provider_id, {})
    key = key or (auth.get('key') if auth.get('type') == 'api' else '') or os.environ.get(env_key, '')
    if not protocol or not base:
        raise ValueError('无法解析此 OpenCode Provider；请显式提供模型测试配置')
    selected = ModelSettings(base_url=base, model_name=model, env_key=env_key or 'CODEGUARD_PROBE_KEY', api_type=protocol)
    credential_ready = isinstance(key, str) and bool(key.strip()) and '{' not in key
    if require_credential and not credential_ready:
        raise ValueError('模型 API Key 不可用；当前探测不支持 OAuth 或文件插值凭据')
    public = selected.model_dump()
    public['env_key'] = env_key or None
    return public, key if credential_ready else ''


# 输入已解析配置、凭据和代理；输出连通性及模型响应状态，最多等待 30 秒、读取 64 KiB。
async def probe_model(settings, key, proxy, *, transport=None):
    protocol = settings['api_type']
    model = settings['model_name']
    body = {'model': model, 'stream': False}
    headers = {'Authorization': f'Bearer {key}'}
    if protocol == 'openai-responses':
        path = '/responses'
        body.update(input='Reply OK.', max_output_tokens=16)
    else:
        path = '/messages' if protocol == 'anthropic' else '/chat/completions'
        body.update(messages=[{'role': 'user', 'content': 'Reply OK.'}], max_tokens=16)
    if protocol == 'anthropic':
        headers = {'x-api-key': key, 'anthropic-version': '2023-06-01'}
    result = {'model_name': model, 'base_url': settings['base_url'], 'api_type': protocol,
              'scope': 'backend_via_egress_proxy', 'reachable': False, 'available': False,
              'http_status': None, 'error': None}
    started = time.monotonic()
    try:
        async with (
            asyncio.timeout(30),
            httpx.AsyncClient(proxy=proxy, transport=transport, trust_env=False,
                              follow_redirects=False, timeout=25) as client,
            client.stream('POST', settings['base_url'] + path, json=body, headers=headers) as response,
        ):
            result.update(reachable=True, http_status=response.status_code)
            if not response.is_success:
                result['error'] = {401: 'authentication_failed', 402: 'payment_required',
                                   403: 'access_denied', 404: 'endpoint_or_model_not_found',
                                   429: 'rate_limited'}.get(response.status_code, 'upstream_http_error')
            else:
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 65536:
                        raise ValueError('response_too_large')
                payload = json.loads(data)
                if protocol == 'openai-compatible':
                    content = [item.get('message', {}).get('content') for item in payload.get('choices', [])]
                elif protocol == 'anthropic':
                    content = [item.get('text') for item in payload.get('content', []) if item.get('type') == 'text']
                else:
                    content = [part.get('text') for item in payload.get('output', [])
                               for part in item.get('content', []) if part.get('type') == 'output_text']
                result['available'] = any(isinstance(text, str) and text.strip() for text in content)
                if not result['available']:
                    result['error'] = 'no_model_text'
    except (TimeoutError, httpx.TimeoutException):
        result['error'] = 'timeout'
    except httpx.HTTPError:
        result['error'] = 'connection_failed'
    except (ValueError, TypeError, AttributeError):
        result['error'] = 'invalid_model_response'
    result['latency_ms'] = round((time.monotonic() - started) * 1000)
    return result


# 输入规范模型地址和当前代理；为本次模型目标注册域名，实际 DNS/私网限制仍由代理执行。
def allow_probe_host(settings, proxy):
    host = urlsplit(settings['base_url']).hostname
    if host not in proxy.allowed:
        proxy.allowed.append(host)
