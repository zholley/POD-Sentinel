import http.client
import socket
import sys
import time
from zoneinfo import ZoneInfo
from desktop import RESOURCES, native_vault, open_dashboard, startup_error, start_tray, background_start
import uvicorn
from app import app

HOST='127.0.0.1'
PORT=8765


def dashboard_running():
    # Check the public page only. Never send credentials or follow redirects.
    connection=http.client.HTTPConnection(HOST,PORT,timeout=1)
    try:
        connection.request('GET','/')
        response=connection.getresponse()
        if response.status!=200:
            return False
        page=response.read(16384)
        return b'<title>POD Sentinel</title>' in page and b'id="sync"' in page
    except (OSError,http.client.HTTPException):
        return False
    finally:
        connection.close()


def launch(background=False):
    if background:
        background_start()
    # Reserve the port before initializing the database, vault or sync timer.
    with socket.socket() as listener:
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        else:
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        deadline=time.monotonic()+4
        while True:
            try:
                listener.bind((HOST,PORT))
                break
            except OSError as exc:
                if dashboard_running():
                    if background:
                        return
                    url=f'http://{HOST}:{PORT}/'
                    if not open_dashboard(url,wait=True):
                        raise SystemExit(f'POD Sentinel is running. Open {url} in your browser.')
                    return
                if time.monotonic()>=deadline:
                    raise SystemExit(f'Cannot start POD Sentinel on port {PORT}. {exc}')
                time.sleep(0.2)
        listener.listen()
        # Uvicorn's console formatter requires a real stderr stream.
        logging_options={'log_config':None} if sys.stderr is None else {}
        server=BrowserServer(uvicorn.Config(app,host=HOST,port=PORT,access_log=False,**logging_options))
        server.background=background
        server.run(sockets=[listener])


class BrowserServer(uvicorn.Server):
    tray=None
    background=False

    def run(self,sockets=None):
        try:
            super().run(sockets=sockets)
        finally:
            if self.tray:
                self.tray.close()
                app.state.tray=None

    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            app.state.request_exit=self.request_exit
            url=f'http://{HOST}:{PORT}/'
            self.tray=start_tray(url,self.request_exit)
            app.state.tray=self.tray
            if not self.background:
                open_dashboard(url)

    def request_exit(self):
        if hasattr(app.state,'stop_monitor'):
            app.state.stop_monitor.set()
        self.should_exit=True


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
    if '--test-credential' in sys.argv:
        from uuid import uuid4
        vault = native_vault('POD Sentinel Test/' + uuid4().hex)
        if vault.read() is not None:
            raise RuntimeError('Unexpected test credential collision')
        try:
            vault.write('synthetic-' * 180)
            if vault.read() != 'synthetic-' * 180:
                raise RuntimeError('Packaged credential round trip failed')
        finally:
            vault.delete()
    else:
        native_vault()
    uvicorn.Config(app, host='127.0.0.1', port=8765, access_log=False, log_config=None).load()
    print('POD Sentinel runtime check passed')


if __name__=='__main__' and '--self-test' in sys.argv:
    self_test()
elif __name__=='__main__':
    try:
        launch(background='--background' in sys.argv)
    except (Exception,SystemExit):
        startup_error()
        raise
