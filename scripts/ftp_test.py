"""FTPS test: python scripts/ftp_test.py <ip> <access_code>
Uploads and deletes a tiny text file. Never starts a print."""
import io, sys, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.printer import _ImplicitFTP
import ssl

ip, code = sys.argv[1:3]
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
ftp = _ImplicitFTP(context=ctx)
def step(label, fn):
    try:
        r = fn(); print(f"OK    {label}", r if r else ""); return True
    except Exception:
        print(f"FAIL  {label}"); traceback.print_exc(limit=2); return False
if step("connect :990", lambda: ftp.connect(ip, 990)) and \
   step("login bblp", lambda: ftp.login("bblp", code)) and \
   step("secure data channel", ftp.prot_p):
    step("list /", lambda: ftp.nlst())
    step("upload test file", lambda: ftp.storbinary("STOR bambufarm_test.txt", io.BytesIO(b"x" * 1024)))
    step("delete test file", lambda: ftp.delete("bambufarm_test.txt"))
    try: ftp.quit()
    except Exception: ftp.close()