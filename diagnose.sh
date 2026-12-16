#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
docker compose ps
curl --max-time 5 -fsS http://127.0.0.1:9443/status
echo
docker compose exec -T backend python - <<'PY'
import asyncio
import android
import station
from aiohttp import ClientSession
async def check():
    print('Boot completed (expected 1)', await android.shell('getprop sys.boot_completed'))
    print('Package installed', 'package:' in await android.shell('pm path '+android.PKG))
    print('Configured device',station.DEVICE)
    async with ClientSession() as session:
        async with session.get(station.CVD+'/devices/'+station.DEVICE+'/files/client.html',ssl=False,timeout=8) as response:
            print('Cuttlefish page status', response.status)
asyncio.run(check())
PY
