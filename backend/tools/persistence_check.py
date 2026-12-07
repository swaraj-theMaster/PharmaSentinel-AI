import json, urllib.request as ur
def token(email):
    req = ur.Request('http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=demo-local-key',
        data=json.dumps({'email': email, 'password': 'DemoOnly123!', 'returnSecureToken': True}).encode(), headers={'Content-Type': 'application/json'})
    return json.loads(ur.urlopen(req).read())['idToken']
def api(path, email):
    return json.loads(ur.urlopen(ur.Request('http://127.0.0.1:8000/api/v1' + path, headers={'Authorization': 'Bearer ' + token(email)})).read())
b = api('/batches/BAT-05', 'manufacturer@demo.example')
print('BAT-05 after restart:', b['batch']['status'], b['cartonsByLocation'])
print('ORD-06 after restart:', api('/orders/ORD-06', 'distributor@demo.example')['order']['status'])
t = api('/transport-requests/TRQ-04', 'warehouse@demo.example')
print('TRQ-04 after restart:', t['request']['status'], [(a['allocation']['id'], a['allocation']['driverId'], len(a['allocation']['packageIds'])) for a in t['allocations']])
print('driver3 login after restart works; active job:', api('/drivers/me/work', 'driver3@demo.example')['active']['shipment']['id'])
