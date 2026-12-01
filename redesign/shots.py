from playwright.sync_api import sync_playwright
P=[("landing","http://127.0.0.1:8081/",1440,True),("landing-mobile","http://127.0.0.1:8081/",390,True),("dashboard","http://127.0.0.1:8082/",1280,False),("dashboard-mobile","http://127.0.0.1:8082/",390,False),("review","http://127.0.0.1:8082/facturas/revision",1280,False),("taxes","http://127.0.0.1:8082/impuestos",1280,True),("fuentes","http://127.0.0.1:8082/ajustes",1280,True),("login","http://127.0.0.1:8082/entrar",1280,False),("registro","http://127.0.0.1:8082/registro",1280,False),("restablecer","http://127.0.0.1:8082/restablecer?token=ejemplo",1280,False)]
with sync_playwright() as p:
  b=p.chromium.launch()
  for scheme in ("light","dark"):
    for name,url,w,full in P:
      pg=b.new_page(viewport={"width":w,"height":900 if w>500 else 844},color_scheme=scheme,device_scale_factor=1 if w>500 else 2)
      pg.goto(url,wait_until="networkidle"); pg.wait_for_timeout(1800)
      assert pg.title()=="Cuadrano",(url,pg.title())
      pg.screenshot(path=f"shots/{name}-{scheme}.png",full_page=full); pg.close()
  b.close()
print("done")
