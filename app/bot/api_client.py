import httpx


class ApiError(Exception):
    def __init__(self, status):
        self.status = status


class Api:
    def __init__(self, base):
        self.client = httpx.AsyncClient(base_url=base.rstrip('/') + '/', timeout=60, trust_env=False)
        self.tokens = {}

    async def request(self, uid, method, path, *, auth=True, **kwargs):
        async def send():
            headers = {'Authorization': 'Bearer ' + self.tokens[uid]['access_token']} if auth else {}
            return await self.client.request(method, path.lstrip('/'), headers=headers, **kwargs)
        if auth and uid not in self.tokens:
            raise ApiError(401)
        r = await send()
        if auth and r.status_code == 401:
            refresh = await self.client.post('auth/refresh', json={'refresh_token': self.tokens[uid]['refresh_token']})
            if refresh.is_success:
                self.tokens[uid] = refresh.json()
                r = await send()
            elif refresh.status_code in (400, 401, 403):
                self.tokens.pop(uid, None)
                raise ApiError(401)
            else:
                raise ApiError(refresh.status_code)
        if not r.is_success:
            raise ApiError(r.status_code)
        return r

    async def json(self, uid, method, path, **kwargs):
        r = await self.request(uid, method, path, **kwargs)
        return r.json() if r.content else None
