"""Linux integration check. A bounded stand-in for each detached process.
Run via slot as a separate part. No T3 server or model is needed."""
import os
import select
import subprocess
import sys
import time

from t3_server import enter


def inside():
    enter()
    # The parent waits for each setsid, not for a scheduling delay. The children
    # retain stdout so the outside reader sees EOF only when all three have gone.
    for name in ('handover', 'spawn', 'model'):
        read, write = os.pipe()
        if not os.fork():
            os.close(read)
            os.setsid()
            os.write(write, b'1')
            os.close(write)
            time.sleep(10)
            os._exit(0)
        os.close(write)
        assert os.read(read, 1) == b'1', name
        os.close(read)
    print('ready', flush=True)


def outside():
    with subprocess.Popen([sys.executable, '-B', __file__, 'inside'],
                          stdout=subprocess.PIPE, bufsize=0) as test:
        assert test.stdout.readline() == b'ready\n'
        assert test.wait(5) == 0
        assert select.select([test.stdout], [], [], 2)[0], 'detached child survived'
        assert test.stdout.read() == b''


if __name__ == '__main__':
    inside() if sys.argv[1:] else outside()
