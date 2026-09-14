from test_dashboard import client

def test_compat_precedes_dashboard_scripts(client):
    for path,script in [('/','app.js'),('/recording','vad.js')]:
        body=client.get(path).text
        assert body.index('/dashboard-assets/compat.js')<body.index('/dashboard-assets/'+script)
    response=client.get('/dashboard-assets/compat.js')
    assert response.status_code==200 and 'replaceChildren' in response.text
