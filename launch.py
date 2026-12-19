import sys
from zoneinfo import ZoneInfo
from desktop import RESOURCES, native_vault, open_dashboard
import uvicorn
from app import app


class BrowserServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            open_dashboard('http://127.0.0.1:8765/')


def self_test():
    # Validate the distribution without starting a server or accessing user data.
    for asset in ('web/index.html', 'web/app.js', 'web/style.css', 'web/favicon.ico',
                  'assets/POD-Sentinel.ico'):
        if not (RESOURCES / asset).is_file():
            raise FileNotFoundError(asset)
    ui = (RESOURCES / 'web/app.js').read_text(encoding='utf-8')
    if 'Account &amp; Help → Connections' not in ui:
        raise RuntimeError('Missing Printify token setup instructions')
    ZoneInfo('America/New_York')
    native_vault()
    uvicorn.Config(app, host='127.0.0.1', port=8765, access_log=False).load()
    print('POD Sentinel runtime check passed')


if __name__=='__main__' and '--self-test' in sys.argv:
    self_test()
elif __name__=='__main__':
    BrowserServer(uvicorn.Config(app,host='127.0.0.1',port=8765,access_log=False)).run()
