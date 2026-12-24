"""Try the T3 UI by hand on an isolated T3 server with a fake agent. Nothing live is
touched and everything goes when you leave: python3 -B tests/t3_ui_demo.py

Type slow, long, tool, ask, approve, or anything else. Leave with ctrl-d."""
import subprocess

from t3_server import REPO, Server, enter, wait_until

if __name__ == '__main__':
    enter()
    print('Starting an isolated T3…')
    server = Server()
    try:
        first = [server.start('hello', 'Say hello'), server.start('tool', 'List the files'),
                 server.start('ask', 'Choose a colour'),
                 server.start('approve', 'Ask before acting', mode='approval-required')]
        wait_until(lambda: all(t.runs and (t.pending() or not t.active()) for t in first))
        subprocess.run(['bash', str(REPO/'bin/cc-t3-ui')])
    finally:
        server.close()
