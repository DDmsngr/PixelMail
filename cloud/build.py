from pathlib import Path
import json
root = Path(__file__).resolve().parent
def read(name): return (root/name).read_text(encoding="utf-8-sig")
parts=[read("mail-core.js"),read("gateway.js")]
for var,name in [("CLOUD_HTML","index.html"),("CLOUD_JS","app.js"),("I18N_JS","../pixelmail/i18n.js")]:
    parts.append("const "+var+"="+json.dumps(read(name),ensure_ascii=False)+";")
(root/"worker.js").write_text("\n".join(parts)+"\n",encoding="utf-8")
