"""cc-t3-ui --new claude|codex: what a typed `claude` or `codex` opens. The box for a new
thread, on the project, account, model and effort that cc-spawn picks for the same folder"""
from pathlib import Path

from t3_client import T3Error, wait_until
from t3_spawn import No, added, defaults, instance, planned, project, selection
from t3_view import Shell

NATIVE = 3  # exit code: T3 cannot take it and nothing was started, so a native one is safe


def shell(client):
    """T3's projects, before the UI runs and subscribes for itself"""
    got, before = Shell(), client.on_event
    client.on_event = lambda name, value: got.apply(value) if name == 'first' else None
    try:
        client.subscribe('first', 'orchestration.subscribeShell', {})
        if not wait_until(lambda: got.loaded, 15):
            raise No('T3 did not answer')
        client.unsubscribe('first')
    finally:
        client.on_event = before
    return got


def values(client, accounts, projects, provider, cwd, account='', model='', effort=''):
    """What the panel starts on, and every model on offer. No when T3 cannot take it"""
    driver, cwd = 'codex' if provider == 'codex' else 'claudeAgent', Path(cwd).resolve()
    place, root = planned(projects, cwd)
    home = ''
    if driver == 'claudeAgent':
        accounts.load([str(root)])
        account = account or accounts.new(str(cwd))
        if account and account not in accounts.homes:
            raise No(f'no account {account}')
        home = accounts.homes.get(account, '')
        if account and accounts.paused(account, str(cwd)):
            raise No(f'new {account} sessions are paused here by account-limits')
    got = {}

    def ask():
        try:
            got['on'] = instance(client.call('server.getConfig', {}), driver, home)
            return True
        except No as error:
            got['why'] = error
    # A T3 that has just started is still finding its providers
    if not wait_until(ask, 3, 0.3):
        raise got['why']
    offers = client.models()
    chosen = selection([m for m in offers if m['instance'] == got['on']], driver, model, effort,
                       defaults(driver, home, cwd))
    return dict(project=place['id'], selection=chosen,
                folder='' if cwd == root else str(cwd)), offers


def prepare(app, args):
    """Opens the box in `app`, not running yet. Says why not, else ''"""
    try:
        first, cwd = shell(app.client), Path.cwd().resolve()
        found, offers = values(app.client, app.accounts, first, args.new, cwd,
                               args.account, args.model, args.effort)
        if not found['project']:  # last, as a native one needs none
            first = added(app.client, lambda: shell(app.client), cwd)
            place, root = project(first, cwd)
            found.update(project=place['id'], folder='' if cwd == root else str(cwd))
    except (No, T3Error) as error:
        return str(error)
    app.shell.projects.update(first.projects)
    app.shell.threads.update(first.threads)
    app.open_new(found, offers, args.thread or '')
    return ''
