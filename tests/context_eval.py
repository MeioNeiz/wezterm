"""Offline context policy replay. No model calls, messages or writes."""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'fleet'))
import context_budget
from codex_fleet import usage, ID


def replay():
    for provider, model, window in [('codex', 'gpt-6.3-astra', 258400),
                                    ('claude', 'claude-opus-4-6', 1000000),
                                    ('claude', 'claude-sonnet-4-6', 200000),
                                    ('codex', 'unknown', 100000)]:
        for role in ('coordinator','worker'):
            limits = context_budget.levels(provider, model, role, window)
            stages = []
            for fill in (25, 50, 70):
                used = window*fill//100
                stage = sum(used >= limit for limit in limits)
                stages.append(('quiet','save','handover','urgent')[stage])
            print(provider,model,window,role,*limits,*stages)


def audit(sid):
    # Explicit, read-only opt-in. Restrict to this checkout, never print text.
    if not ID.fullmatch(sid):
        raise ValueError('expected native UUID')
    root = Path.home()/'.codex'
    record = json.loads((root/'fleet/records'/(sid+'.json')).read_text())
    path = Path(record['path']).resolve()
    if (Path(record['cwd']).resolve() != Path(__file__).resolve().parents[1]
            or not path.is_relative_to((root/'sessions').resolve())):
        raise ValueError('expected a local WezTerm tooling rollout')
    total = compact = matches = 0
    windows, models = set(), set()
    peak = 0
    last = None
    paired = before = None
    with path.open('rb') as stream:
        meta = json.loads(stream.readline())
        if meta['type'] != 'session_meta' or meta['payload']['id'] != sid:
            raise ValueError('wrong session')
        for line in stream:
            if not line.endswith(b'\n'):
                break
            row = json.loads(line)
            p = row.get('payload') or {}
            if row['type'] == 'compacted':
                compact += 1
                before, paired = paired, None
                last = None
            elif row['type'] == 'token_usage_record' and p.get('thread_id') == sid:
                last = ((p.get('usage') or {}).get('total_tokens'),p.get('model'))
                models.add(p.get('model'))
            elif row['type'] == 'event_msg' and p.get('type') == 'token_count':
                value = usage(p.get('info'))
                if value:
                    total += 1
                    if last and value[2] == last[0]:
                        matches += 1
                        paired = (last[1],value[2],value[1])
                        if before:
                            print('compact',compact,'before',*before,'first paired after',*paired)
                            before = None
                    last = None
                    windows.add(value[1])
                    peak = max(peak,value[2])
    print('samples',total,'paired',matches,'models',sorted(models),'windows',sorted(windows),
          'peak',peak,'compacted',compact)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        replay()
    for sid in sys.argv[1:]:
        audit(sid)
