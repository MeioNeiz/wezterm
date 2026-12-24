"""An MCP server on stdio with one tool, `close`, that asks a person before it answers"""
import json
import sys


def out(**m):
    print(json.dumps(dict(m, jsonrpc='2.0')), flush=True)


for line in sys.stdin:
    m = json.loads(line)
    if m.get('method') == 'initialize':
        out(id=m['id'], result={'protocolVersion': m['params']['protocolVersion'],
                                'capabilities': {'tools': {}},
                                'serverInfo': {'name': 'tickets', 'version': '1'}})
    elif m.get('method') == 'tools/list':
        out(id=m['id'], result={'tools': [{'name': 'close', 'description': 'Close a ticket',
                                           'inputSchema': {'type': 'object', 'properties': {}}}]})
    elif m.get('method') == 'tools/call':
        call = m['id']
        out(id='ask', method='elicitation/create', params={
            'message': 'Close ticket 7?', 'requestedSchema': {'type': 'object', 'properties': {}}})
    elif m.get('id') == 'ask':
        said = json.dumps(m.get('result') or m.get('error'))
        out(id=call, result={'content': [{'type': 'text', 'text': 'It said ' + said}]})
    elif 'id' in m and 'method' in m:
        out(id=m['id'], result={})
