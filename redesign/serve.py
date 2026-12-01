# Local preview server with clean URLs (/privacidad -> privacidad.html) and 404.html. Usage: python3 serve.py DIR PORT
import http.server, os, sys
root, port = sys.argv[1], int(sys.argv[2])
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(s, *a, **k): super().__init__(*a, directory=root, **k)
    def send_head(s):
        p = s.path.split('?')[0].split('#')[0]
        fs = os.path.join(root, p.lstrip('/'))
        if not os.path.exists(fs) and os.path.exists(fs + '.html'): s.path = p + '.html'
        elif not os.path.exists(fs) and not p.endswith('/'):
            s.send_response(404); s.send_header('Content-Type','text/html; charset=utf-8'); s.end_headers()
            for n in ('404.html','_not-found.html'):
                f=os.path.join(root,n)
                if os.path.exists(f): return open(f,'rb')
            return None
        return super().send_head()
http.server.ThreadingHTTPServer(('127.0.0.1', port), H).serve_forever()
