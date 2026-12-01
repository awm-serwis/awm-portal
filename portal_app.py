import os, json, sqlite3, secrets, hashlib, hmac, zipfile, tempfile, shutil, subprocess, io
from pathlib import Path
from datetime import datetime
from flask import Flask, request, jsonify, send_file, session, Response

app = Flask(__name__)
app.secret_key = os.getenv('AWM_SECRET_KEY', 'awm-portal-53-change-me')
BASE = Path(__file__).resolve().parent
DATA = Path(os.getenv('AWM_DATA_DIR', str(BASE / 'data')))
FILES = DATA / 'files'
DATA.mkdir(parents=True, exist_ok=True); FILES.mkdir(parents=True, exist_ok=True)
DB = DATA / 'portal.db'
API_KEY = os.getenv('AWM_API_KEY', 'AWM-CHANGE-ME')
ADMIN_USER = os.getenv('AWM_ADMIN_USER', 'AWM')
ADMIN_PASS = os.getenv('AWM_ADMIN_PASS', 'AWM-START-2026')

def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c

def ph(p,s=None):
    s=s or secrets.token_hex(16)
    return s+'$'+hashlib.pbkdf2_hmac('sha256',p.encode(),s.encode(),120000).hex()

def okp(p,h):
    try:
        s,_=h.split('$',1); return hmac.compare_digest(ph(p,s),h)
    except: return False

def init_db():
    c=db(); c.executescript('''
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,login TEXT UNIQUE,pass TEXT,role TEXT);
    CREATE TABLE IF NOT EXISTS vehicles(id INTEGER PRIMARY KEY,portal_id TEXT UNIQUE,marka TEXT,model TEXT,rej TEXT,vin TEXT,przebieg TEXT,rok TEXT,updated TEXT,active INTEGER DEFAULT 1,show_opis INTEGER DEFAULT 1,show_wycena INTEGER DEFAULT 1,show_raport INTEGER DEFAULT 1,show_soh INTEGER DEFAULT 0,show_wycena_ai INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY,vehicle_id INTEGER,kind TEXT,name TEXT,path TEXT);
    CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY,vehicle_id INTEGER,user TEXT,text TEXT,created TEXT,read INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS announcements(id INTEGER PRIMARY KEY,text TEXT,created TEXT);
    ''')
    cols={r[1] for r in c.execute('pragma table_info(vehicles)').fetchall()}
    for col in ('show_opis','show_wycena','show_raport','show_soh','show_wycena_ai'):
        if col not in cols: c.execute(f'alter table vehicles add column {col} INTEGER DEFAULT 1')

    acols={r[1] for r in c.execute('pragma table_info(announcements)').fetchall()}
    if 'important' not in acols:
        c.execute('alter table announcements add column important INTEGER DEFAULT 0')

    # Konto startowe tylko przy pierwszym uruchomieniu. Nie odtwarzaj
    # usunietego administratora AWM, jesli inny administrator juz istnieje.
    if not c.execute("select 1 from users where role in ('admin','admin_disabled')").fetchone():
        c.execute('insert into users(login,pass,role) values(?,?,?)',(ADMIN_USER,ph(ADMIN_PASS),'admin'))
    c.commit(); c.close()
init_db()

def api_ok(): return hmac.compare_digest(request.headers.get('X-AWM-Key',''), API_KEY)
def safe(n): return ''.join(ch for ch in Path(n).name if ch.isalnum() or ch in ' ._-()[]')[:160] or 'plik'
def _awm_meta_registration(meta):
    """Wsteczna zgodnosc z roznymi wersjami desktop AWM."""
    for key in ('rejestracja','rej','nr_rejestracyjny','nr_rej','registration','registration_number','plate'):
        value=str(meta.get(key) or '').strip()
        if value: return value
    data=meta.get('data')
    if isinstance(data,dict): return _awm_meta_registration(data)
    return ''

def vdict(r):
    return {'id':r['portal_id'] or str(r['id']),'marka':r['marka'],'model':r['model'],'rejestracja':r['rej'],'rej':r['rej'],'vin':r['vin'],'przebieg':r['przebieg'],'rok':r['rok'],'aktualizacja':r['updated'],'updated':r['updated'],'active':bool(r['active']),'show_opis':bool(r['show_opis']),'show_wycena':bool(r['show_wycena']),'show_raport':bool(r['show_raport']),'show_soh':bool(r['show_soh']),'show_wycena_ai':bool(r['show_wycena_ai'])}

HTML = r'''<!doctype html><html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AWM Portal</title><style>
*{box-sizing:border-box}html,body{min-height:100%}body{margin:0;font:14px "Segoe UI",Arial,sans-serif;color:#14241e;background:#eef5f2}.top{height:142px;color:#fff;display:flex;align-items:center;padding:0 4.5%;position:relative;overflow:hidden;background:linear-gradient(90deg,#003c2c 0%,#004c37 34%,#00533b 100%);box-shadow:0 5px 18px #063b2b22}.top:before{content:"";position:absolute;inset:0 31% 0 34%;background-image:linear-gradient(90deg,#004633 0%,transparent 22%,transparent 78%,#005039 100%),url("data:image/jpeg;base64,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");background-size:cover;background-position:center;opacity:.78}.brandbox,.slogan,.who{position:relative;z-index:2}.brand{font-size:36px;font-weight:950;letter-spacing:.3px}.brand b{color:#22d17d}.sub{font-size:15px;opacity:.88;margin-top:5px}.slogan{margin-left:auto;margin-right:98px;font-family:Georgia,serif;font-style:italic;font-size:22px;line-height:1.05;text-align:center;transform:rotate(-2deg)}.slogan:after{content:"";display:block;width:82px;height:3px;background:#16d878;margin:7px auto 0;transform:skew(-24deg)}.who{display:flex;align-items:center;gap:12px;font-weight:700}.status{color:#20dd83}.avatar{width:42px;height:42px;border-radius:50%;background:#fff;color:#08704d;display:inline-flex;align-items:center;justify-content:center;font-weight:900;font-size:17px}.wrap{max-width:1600px;margin:auto;padding:20px 34px 60px;position:relative}.wrap:before{content:"";position:fixed;z-index:-2;inset:142px 0 0;background:linear-gradient(#f7faf9dd,#edf5f2e8),radial-gradient(circle at 20% 20%,#fff 0,#eaf3ef 45%,#dceae4 100%)}.watermark{position:fixed;z-index:-1;left:50%;top:73%;transform:translate(-50%,-50%);width:min(760px,62vw);opacity:.065;pointer-events:none}.watermark .car{height:115px;border:12px solid #174c3b;border-color:#174c3b transparent transparent transparent;border-radius:55% 55% 0 0;transform:skew(-12deg);margin:0 80px -25px}.watermark .awm{font-size:min(16vw,220px);line-height:.78;font-weight:950;letter-spacing:-12px;color:#174c3b;text-align:center}.watermark .wm-sub{text-align:center;font-size:28px;font-weight:700;color:#174c3b;letter-spacing:1px}.card,.row,.stat{background:#fff;border:1px solid #dce7e2;box-shadow:0 8px 24px #0a3d2b12}.login{max-width:430px;margin:8vh auto;padding:30px;border-radius:18px}.login input,.search{width:100%;padding:15px 18px;border:1px solid #cbd8d3;border-radius:12px;background:#fff;font-size:15px;outline:none}.login input{margin:7px 0}.btn{border:0;border-radius:12px;padding:14px 22px;font-weight:800;cursor:pointer;background:#0a9a57;color:#fff;font-size:14px}.ghost{background:#edf4f1;color:#17352a}.stats{display:flex;gap:10px;margin-bottom:14px}.stats .stat{width:auto;min-width:92px;min-height:0;padding:6px 9px;border-radius:12px}.stats .stat .ico{width:27px;height:27px;border-radius:7px;font-size:14px}.stats .stat strong{font-size:15px}.stats .stat span{font-size:9px;margin-top:0}.stat{border-radius:16px;padding:18px 22px;display:flex;gap:16px;align-items:center;min-height:96px}.ico{width:56px;height:56px;border-radius:15px;background:#edf7f3;display:flex;align-items:center;justify-content:center;font-size:28px}.stat:nth-child(3) .ico{background:#fff6df}.stat strong{font-size:26px}.stat span{display:block;color:#62766e;font-weight:800;margin-top:4px;font-size:13px}.toolbar{display:grid;grid-template-columns:1fr auto auto;grid-template-rows:auto auto;gap:8px 12px;margin-bottom:22px;align-items:center}.questionbox{grid-column:3;grid-row:1;margin:0;background:#fff;border:1px solid #dce7e2;border-radius:12px;padding:9px 14px;box-shadow:0 3px 14px #0a3d2b0c;min-width:150px}.questionhead{display:flex;align-items:center;gap:7px;font-weight:900;color:#17352a;cursor:pointer;font-size:12px;white-space:nowrap}.questionhead small{display:none}.questioneditor{display:none;margin-top:15px}.questioneditor.on{display:block}.questioneditor{position:absolute;right:0;top:100%;z-index:30;width:min(620px,calc(100vw - 40px));background:#fff;border:1px solid #dce7e2;border-radius:14px;padding:16px;box-shadow:0 12px 32px #0a3d2b26}.questionbox{position:relative}.questioneditor input.questionname{width:100%;height:46px;border:1px solid #cbd8d3;border-radius:12px;padding:0 14px;font:inherit;font-size:15px;box-sizing:border-box;margin-bottom:10px}.questioneditor textarea{width:100%;min-height:260px;resize:vertical;border:1px solid #cbd8d3;border-radius:12px;padding:16px;font:inherit;font-size:15px;box-sizing:border-box}.questionnote{margin-top:9px;color:#7b8b85;font-size:12px;font-weight:700}.awminfo{margin:0 0 18px;background:linear-gradient(90deg,#f4fbf7,#fff);border:1px solid #cfe4da;border-left:5px solid #0a9a57;border-radius:14px;padding:14px 18px;box-shadow:0 4px 16px #0a3d2b0c;display:flex;gap:14px;align-items:flex-start}.awminfo .infoicon{font-size:24px}.awminfo b{display:block;color:#17352a;font-size:14px;margin-bottom:4px}.awminfo.active b{font-size:11px;font-weight:400;color:#71827b}.awminfo.active .infoicon{font-size:18px}.awminfo p{margin:0;color:#425b52;font-size:18px;line-height:1.45;font-weight:700}.awminfo small{margin-left:auto;color:#8a9a94;white-space:nowrap}.awm-important{overflow:hidden;white-space:nowrap;background:#fff;border-radius:10px;padding:16px 0;margin:8px 0 8px auto;width:min(78vw,1180px);min-height:58px;display:flex;align-items:center}.awm-important span{display:inline-block;white-space:nowrap;font-size:22px;font-weight:800;color:#9a5b00;padding-right:120px}.awm-track{display:flex;width:max-content;animation:awmTicker 25s linear infinite;will-change:transform}@keyframes awmTicker{0%{transform:translateX(8vw)}100%{transform:translateX(-100%)}}.awm-cols{display:grid;grid-template-columns:28% 72%;gap:18px;width:100%}.awm-normal,.awm-urgent{min-width:0}.awm-col-title{font-size:11px;font-weight:700;color:#71827b;margin:0 0 7px}.awm-col-title.urgent{color:#9a5b00}.awm-normal-item{padding:6px 0;border-bottom:1px solid #e4ece8}.awm-normal-item span{font-size:12px;font-weight:400;color:#82928c}.awm-urgent .awm-important{width:72%;margin:0 0 8px auto}@media(max-width:800px){.awm-cols{grid-template-columns:1fr}}.awm-urgent-full,.awm-normal-full{width:100%}.awm-urgent-full .awm-important{width:100%;margin:4px 0 12px}.awm-normal-full{display:block}.awm-normal-item{width:100%;box-sizing:border-box;padding:10px 0;border-bottom:1px solid #e4ece8}.awm-msg{white-space:pre-wrap;word-break:normal;overflow-wrap:break-word;font-size:18px;font-weight:700;line-height:1.45}.searchbox{position:relative}.searchbox:before{content:"⌕";position:absolute;left:16px;top:8px;font-size:31px;color:#0d2019}.search{padding-left:52px;height:58px;box-shadow:0 3px 14px #0a3d2b0c}.searchbtn{min-width:135px;font-size:16px}.row{display:grid;grid-template-columns:190px minmax(275px,1.05fr) minmax(320px,.95fr);gap:11px;align-items:center;padding:8px 10px;border-radius:11px;margin-bottom:9px}.picwrap{position:relative}.pic{width:180px;height:110px;object-fit:cover;border-radius:12px;background:#e7eeeb;cursor:zoom-in}.photocount{position:absolute;left:12px;bottom:12px;background:#183c32dd;color:#fff;border-radius:9px;padding:7px 10px;font-weight:800}.vtitle{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.vtitle b{font-size:18px}.badge{background:#dff7e9;color:#0b9b56;border-radius:18px;padding:8px 13px;font-weight:900}.details{display:grid;grid-template-columns:repeat(4,minmax(72px,1fr));gap:7px;margin-top:9px}.label{color:#6d7d76;font-size:12px}.val{font-weight:800;margin-top:3px;word-break:break-word}.tags{display:flex;gap:9px;margin-top:20px}.tag{background:#edf3f1;border-radius:10px;padding:9px 14px;font-size:12px;font-weight:800;color:#3b554c}.actions{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;align-items:stretch}.a{padding:16px 10px;border-radius:13px;min-height:112px;display:flex;align-items:center;justify-content:center;text-align:center;box-shadow:0 7px 15px #0002;color:#fff;text-decoration:none;font-weight:900;font-size:13px;line-height:1.35;background:linear-gradient(#278ef1,#1168c7)}.docempty{background:#e6ece9!important;color:#6f7e77!important;box-shadow:none!important;border:1px dashed #b9c7c1!important;cursor:default}.docempty small{font-size:9px;font-weight:700}.green{background:linear-gradient(#12b967,#087c45)}.dark{background:linear-gradient(#28443c,#142a24)}.gold{background:linear-gradient(#f2b40f,#c47d00)}.muted{color:#6d7d76}.hidden{display:none}.empty{padding:58px;text-align:center;border-radius:18px}.aimodal{display:none;position:fixed;z-index:130;inset:0;background:#000b;padding:2vh 2vw;overflow:auto}.aimodal.on{display:block}.aipanel{max-width:1420px;margin:auto;background:#f7faf8;border-radius:16px;min-height:92vh;padding:18px;box-shadow:0 18px 60px #0005}.aihead{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px}.aihead h2{margin:0;font-size:27px}.aihead h2 span{color:#0b8c4a}.aiclose{border:0;border-radius:10px;padding:8px 13px;font-size:22px;cursor:pointer}.aigrid{display:grid;grid-template-columns:280px 1fr;gap:16px}.aiveh,.aibox{background:white;border:1px solid #dbe7e1;border-radius:12px;padding:14px}.aiveh img{width:100%;height:170px;object-fit:cover;border-radius:9px;background:#e9efec}.aiveh h3{font-size:22px;margin:12px 0 4px}.aikv{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:14px}.aikv div:nth-child(odd){color:#65756e}.aikv div:nth-child(even){font-weight:800}.aicontent{display:grid;gap:12px}.aimetrics{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}.aimetric{background:white;border:1px solid #dbe7e1;border-radius:12px;padding:16px}.aimetric b{display:block;font-size:24px;margin-top:8px}.aimetric.red{background:#fff3f1;color:#c52218}.aivalue{background:#eaf8ef;border:1px solid #c7ead3;border-radius:12px;padding:18px;display:flex;justify-content:space-between;align-items:center}.aivalue strong{font-size:35px}.aibodygrid{display:grid;grid-template-columns:1.25fr .75fr;gap:12px}.aifact{padding:9px 0;border-bottom:1px solid #e4ece8;display:flex;justify-content:space-between}.aiplaceholder{background:#f1f5f3;border:1px dashed #b9cbc2;border-radius:10px;padding:16px;color:#60726a;line-height:1.5}.aibadge{background:#dff4e7;color:#087c45;border-radius:20px;padding:5px 10px;font-weight:800;font-size:12px}@media(max-width:900px){.aigrid,.aibodygrid{grid-template-columns:1fr}.aimetrics{grid-template-columns:repeat(2,1fr)}}.docmodal{display:none;position:fixed;z-index:120;inset:0;background:#000b;padding:3vh 3vw;align-items:center;justify-content:center}.docmodal.on{display:flex}.docbox{width:min(1200px,94vw);height:92vh;background:#fff;border-radius:14px;overflow:hidden;display:flex;flex-direction:column}.dochead{min-height:58px;padding:10px 14px;display:flex;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid #dce7e2}.dochead>div{display:flex;gap:8px;align-items:center}.docdownload,.docclose{border:0;border-radius:9px;padding:9px 13px;background:#edf4f1;color:#17352a;text-decoration:none;font-weight:800;cursor:pointer}.docclose{font-size:22px;padding:5px 12px}.docbox iframe{width:100%;flex:1;border:0;background:#f3f5f4}.docfallback{padding:7px 14px;font-size:12px;color:#6d7d76;text-align:center}.modal{display:none;position:fixed;z-index:99;inset:0;background:#000d;align-items:center;justify-content:center}.modal.on{display:flex}.modal img{max-width:92vw;max-height:90vh;object-fit:contain;border-radius:8px}.nav{position:fixed;top:50%;font-size:48px;color:#fff;cursor:pointer;padding:20px;user-select:none}.prev{left:2vw}.next{right:2vw}.close{position:fixed;right:3vw;top:2vh;color:#fff;font-size:38px;cursor:pointer}@media(max-width:1150px){.row{grid-template-columns:240px 1fr}.actions{grid-column:1/-1}.pic{width:230px}.details{grid-template-columns:repeat(2,1fr)}}@media(max-width:760px){.top{height:auto;min-height:120px}.top:before,.slogan{display:none}.brand{font-size:29px}.stats{grid-template-columns:repeat(2,1fr)}.toolbar{grid-template-columns:1fr auto}.toolbar .filterbtn{display:none}.row{grid-template-columns:1fr}.pic{width:100%;height:220px}.actions{grid-template-columns:repeat(2,1fr)}.details{grid-template-columns:repeat(2,1fr)}}

/* User appearance controls */
body{font-size:calc(14px * var(--ui-scale,1))}.vehicle{transform-origin:top left}.compact .vehicle{padding:12px 14px;margin-bottom:10px}.compact .vehicle h2{font-size:20px}.largecards .vehicle{padding:28px;margin-bottom:24px}.bw{filter:grayscale(1)}.highcontrast{filter:contrast(1.22)}
.appearance-head{display:flex;justify-content:flex-end;align-items:center;gap:8px;margin:0 0 8px;color:#62766e;font-size:12px;font-weight:700}.gearbtn{width:38px;height:38px;border:1px solid #bfd0c9;background:#fff;border-radius:9px;font-size:20px;cursor:pointer;color:#19352c}.appearance-panel{display:none;background:#fff;border:1px solid #d3dfda;border-radius:12px;padding:12px 14px;margin:0 0 14px;box-shadow:0 4px 16px #0a3d2b12}.appearance-panel.open{display:block}.appearance{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.appearance select,.appearance button{height:36px;border:1px solid #bfd0c9;background:#fff;border-radius:8px;padding:0 10px;color:#19352c}.appearance label{font-size:12px;font-weight:700}.darkmode{background:#18201e;color:#eef6f2}.darkmode .card,.darkmode .vehicle,.darkmode .stat,.darkmode .toolbar{background:#26312e;color:#eef6f2}.compact .row{grid-template-columns:112px minmax(185px,.95fr) minmax(220px,.9fr);gap:6px;padding:5px 7px;margin-bottom:6px;border-radius:8px;min-height:0}.compact .pic{width:108px;height:68px;border-radius:6px}.compact .photocount{left:4px;bottom:4px;padding:2px 4px;font-size:8px}.compact .vtitle{gap:4px}.compact .vtitle b{font-size:12px}.compact .badge{padding:2px 5px;font-size:7px}.compact .details{gap:3px;margin-top:4px}.compact .label{font-size:7px}.compact .val{font-size:9px}.compact .tags{margin-top:4px;gap:3px}.compact .tag{padding:2px 5px;font-size:7px}.compact .actions{gap:3px}.compact .a{min-height:34px;padding:3px;font-size:7px;line-height:1.05}.largecards .row{grid-template-columns:225px minmax(315px,1.1fr) minmax(365px,1fr);gap:14px;padding:9px 11px;margin-bottom:10px;border-radius:12px}.largecards .pic{width:215px;height:130px}.largecards .vtitle b{font-size:20px}.largecards .details{gap:9px;margin-top:11px}.tiles #list{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;align-items:start}.tiles .row{display:flex;flex-direction:column;align-items:stretch;gap:8px;margin:0;padding:10px;border-radius:12px;min-width:0}.tiles .picwrap{width:100%}.tiles .pic{width:100%;height:145px}.tiles .vtitle{gap:6px}.tiles .vtitle b{font-size:17px}.tiles .badge{padding:4px 7px;font-size:9px}.tiles .details{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin-top:8px}.tiles .tags{margin-top:8px;gap:5px;flex-wrap:wrap}.tiles .tag{padding:5px 7px;font-size:9px}.tiles .actions{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.tiles .a{min-height:48px;padding:6px;font-size:9px;line-height:1.15}.tiles-small #list{grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:8px}.tiles-small .pic{height:105px}.tiles-small .row{padding:7px;gap:5px}.tiles-small .vtitle b{font-size:14px}.tiles-small .details{gap:4px;margin-top:5px}.tiles-small .actions{gap:4px}.tiles-small .a{min-height:40px;padding:4px;font-size:8px}.tiles-large #list{grid-template-columns:repeat(auto-fit,minmax(390px,1fr));gap:16px}.tiles-large .pic{height:190px}.tiles-large .row{padding:14px;gap:11px}.tiles-large .vtitle b{font-size:20px}.tiles-large .a{min-height:58px;font-size:10px}@media(max-width:760px){.tiles #list{grid-template-columns:1fr}}

.tile-bold #list{font-weight:700}.tile-italic #list{font-style:italic}.tile-left #list{text-align:left}.tile-center #list{text-align:center}.tile-right #list{text-align:right}.tile-left #list .row *{text-align:left}.tile-center #list .row *{text-align:center}.tile-right #list .row *{text-align:right}.tile-size-wrap{display:none;align-items:center;gap:8px}.tiles .tile-size-wrap{display:contents}.tile-settings{display:flex;gap:7px;align-items:center;flex-wrap:wrap;width:100%;padding:8px 0;border-top:1px solid #dce7e2;margin-top:3px}.tile-settings-title{font-weight:800;margin-right:4px}.tile-settings.open{display:flex}.tile-settings button{height:34px;border:1px solid #bfd0c9;background:#fff;border-radius:7px;padding:0 10px}.tile-settings button.on{outline:2px solid #1a8f63}

/* AWM compact vehicle action tiles */
.actions{gap:5px!important;justify-content:flex-end!important}
.actions .a{width:100px!important;min-width:100px!important;max-width:100px!important;min-height:30px!important;height:30px!important;padding:2px 5px!important;border-radius:8px!important;font-size:8px!important;line-height:8px!important;box-shadow:0 2px 4px #0003!important}
.actions .a small{font-size:6px!important;line-height:6px!important}
@media(max-width:700px){
 .actions{gap:4px!important;display:grid!important;grid-template-columns:repeat(2,78px)!important;justify-content:start!important}
 .actions .a{width:78px!important;min-width:78px!important;max-width:78px!important;height:28px!important;min-height:28px!important;font-size:7px!important;line-height:7px!important;border-radius:7px!important}
}

/* AWM compact top statistics */
.stats{gap:14px!important;margin-bottom:12px!important}
.stat{min-height:58px!important;height:58px!important;padding:8px 16px!important;border-radius:12px!important}
.stat .ico{width:36px!important;height:36px!important;border-radius:10px!important;font-size:19px!important}
.stat strong{font-size:20px!important;line-height:20px!important}
.stat span{font-size:9px!important;margin-top:3px!important}
@media(max-width:700px){
 .stats{gap:7px!important;grid-template-columns:repeat(2,1fr)!important}
 .stat{height:52px!important;min-height:52px!important;padding:6px 9px!important}
 .stat .ico{width:32px!important;height:32px!important;font-size:16px!important}
 .stat strong{font-size:17px!important}
 .stat span{font-size:8px!important}
}

/* AWM softer action tiles */
.actions .a{filter:saturate(.55)!important;box-shadow:0 1px 3px #0002!important;border-color:#9aa9a3!important}
.actions .a.blue{background:#75a9cf!important}
.actions .a.dark{background:#60736d!important}
.actions .a.green{background:#66a98a!important}
.actions .a.orange{background:#d6ad54!important}
.actions .a.disabled{background:#e7eeeb!important;color:#71807a!important;filter:saturate(.3)!important}

/* AWM text-only action tiles */
.actions .a{font-size:10px!important;font-weight:800!important;line-height:1!important;letter-spacing:.15px!important;display:flex!important;align-items:center!important;justify-content:center!important}
.actions .a br{display:none!important}
.actions .a .ico,.actions .a .icon,.actions .a i,.actions .a svg{display:none!important}

/* AWM force text-only vehicle buttons */
.actions .a::before,.actions .a::after{content:none!important;display:none!important}
.actions .a{background-image:none!important;text-indent:0!important;font-size:10px!important;font-weight:800!important;line-height:1!important;text-align:center!important}

/* AWM action buttons visibility fix */
.actions .a{color:#fff!important;opacity:1!important;visibility:visible!important;font-size:10px!important;font-weight:800!important;line-height:1.05!important;text-shadow:none!important}
.actions .a.gold{color:#26322e!important}
.actions .docempty{color:#60736d!important;font-size:8px!important}
.actions .docempty small{display:block!important;color:#7b8984!important}

/* AWM final vehicle button palette */
.actions .a.blue{background:#75a9cf!important;color:#fff!important}
.actions .a.dark{background:#71817c!important;color:#fff!important}
.actions .a.green{background:#8eae9f!important;color:#fff!important}
.actions .a.gold{background:#d6b45e!important;color:#26322e!important}

/* AWM group vehicle action buttons together */
.actions{display:flex!important;justify-content:flex-start!important;gap:8px!important;width:auto!important;margin-left:auto!important;margin-right:12px!important}
.actions .a{margin:0!important}
@media(max-width:700px){
 .actions{display:grid!important;grid-template-columns:repeat(2,78px)!important;gap:5px!important;margin-left:0!important;margin-right:0!important}
}

/* AWM valuation request / working indicator */
.actions .aireqbtn{background:#eef2f0!important;color:#34423d!important;border:1px solid #cfd8d4!important}
.actions .aireqbtn.working{background:#fff3cd!important;color:#5f4b00!important;border-color:#e5c75f!important}
.actions .aireqbtn.current{background:#e2f3e9!important;color:#23633c!important;border-color:#9bc9aa!important}
.actions .aireqbtn .hourglass{display:inline-block!important;font-size:15px!important;margin-right:5px}
.actions .aireqbtn.working .hourglass{animation:awmHourglass 1.1s linear infinite}
@keyframes awmHourglass{0%{transform:rotate(0deg)}50%{transform:rotate(180deg)}100%{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.actions .aireqbtn.working .hourglass{animation:none}}

/* AWM AI valuation amount under button */
.actions .aivalbtn{height:auto!important;min-height:34px!important;display:flex!important;flex-direction:column!important;align-items:center!important;justify-content:center!important;line-height:1.05!important;padding:5px 10px!important}
.actions .aivalbtn small{display:block!important;margin-top:3px!important;color:#d61f1f!important;font-size:11px!important;font-weight:900!important;line-height:1!important}

/* AWM: refined original buttons — typography and corners only */
#list .row .actions .a{
 border-radius:7px!important;
 font-family:Arial,Helvetica,sans-serif!important;
 font-size:11px!important;
 font-weight:800!important;
 line-height:1.1!important;
 letter-spacing:0!important;
 text-shadow:none!important;
 text-rendering:optimizeLegibility!important;
 box-shadow:0 2px 3px rgba(0,0,0,.28)!important;
 border:1px solid rgba(35,58,52,.32)!important;
}
#list .row .actions .a.green{font-size:9px!important;line-height:1.05!important;white-space:normal!important}

/* AWM R137 - numer rejestracyjny oraz data ostatniej publikacji. */
#list .awm-reg-tag{display:inline-block;font-weight:800;font-size:12px;color:#173b30;white-space:normal;overflow-wrap:anywhere}
#list .awm-published-tag{display:inline-flex;align-items:center;color:#395b4e;font-size:11px;font-weight:700;padding:5px 7px;background:#f0f6f3;border-radius:7px}
#list .vtitle{flex-wrap:wrap;gap:8px}
#list .tags{flex-wrap:wrap;gap:6px;margin-top:8px}

/* AWM vehicle data order: year, mileage, registration, VIN */
/* Compact vehicle metadata: keep columns adjacent instead of stretching across card. */
#list .row .details{grid-template-columns:62px 93px 114px minmax(175px,210px)!important;gap:9px!important;justify-content:start!important}
@media(max-width:900px){#list .row .details{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:6px!important}}
@media(max-width:1150px) and (min-width:901px){#list .row .details{grid-template-columns:62px 84px 106px minmax(150px,190px)!important;gap:7px!important}}

/* AWM: belka nawigacyjna i powitanie – stabilny uklad desktop/mobile. */
.awm-nav-bar{display:flex;align-items:center;justify-content:flex-start;flex-wrap:wrap;gap:10px;padding:10px 12px;background:#f1f7f4;border-bottom:1px solid #cbded3;min-height:58px}
.awm-nav-bar a{flex-shrink:0}
/* Warsztat: dwa skrzyżowane klucze w kwadratowej ikonie 38 × 38 px. */
.awm-nav-bar .awm-workshop-icon{display:inline-flex;width:38px;height:38px;flex:0 0 38px;align-items:center;justify-content:center;border:1px solid #bfd0c9;border-radius:9px;background:#fff;color:#19352c;text-decoration:none;cursor:pointer}
.awm-nav-bar .awm-workshop-icon:hover{background:#e6f1ed;border-color:#84a797}
.awm-nav-bar .awm-workshop-icon:focus-visible{outline:3px solid #38b887;outline-offset:2px}
/* Przycisk mikrofonu w rozmiarze ikonki Ustawienia. */
.awm-nav-bar .awm-recorder-icon{display:inline-flex;width:38px;height:38px;flex:0 0 38px;align-items:center;justify-content:center;background:#fff;border:1px solid #bfd0c9;border-radius:9px;color:#19352c;text-decoration:none;font-size:21px;line-height:1;cursor:pointer}
.awm-nav-bar .awm-recorder-icon:hover{background:#e6f1ed;border-color:#84a797}
.awm-nav-bar .awm-recorder-icon:focus-visible{outline:3px solid #38b887;outline-offset:2px}
/* Status pulpitu AWM na białym pasku — po prawej, bez ramki. */
.awm-nav-bar .who{position:relative;z-index:2;margin-left:auto;margin-right:26px;display:flex;justify-content:flex-end;min-width:0;align-items:center}
@media(max-width:780px){.awm-nav-bar .who{margin-right:20px}}
@media(max-width:520px){.awm-nav-bar .who{flex:1 1 100%;width:100%;margin:2px 20px 0 0;justify-content:flex-end}}

/* Nazwisko/imie zalogowanego rzeczoznawcy w dolnym prawym rogu zielonego naglowka. */
.top #awmWelcome{display:none;position:absolute;right:16px;bottom:13px;z-index:16;color:#fff;font-family:Georgia,'Times New Roman',serif;font-size:clamp(16px,2vw,19px);font-weight:700;font-style:italic;line-height:1.2;text-align:right;white-space:nowrap;text-shadow:0 2px 3px #002a20;max-width:calc(100% - 32px)}
@media(max-width:780px){.awm-nav-bar{gap:8px;padding:10px 12px}.top #awmWelcome{right:16px;bottom:12px;font-size:17px}}
/* AWM seasonal decoration: December only. */
#awmInfoBox{position:relative;overflow:visible}
#awmInfoBox .awm-santa-hat{display:none;position:absolute;top:-29px;right:-5px;width:86px;height:66px;pointer-events:none;z-index:5;transform:rotate(13deg);filter:drop-shadow(0 3px 3px #0003)}
#awmInfoBox.xmas .awm-santa-hat{display:block}
#awmInfoBox.xmas small{margin-right:66px}
@media(max-width:700px){#awmInfoBox .awm-santa-hat{width:63px;height:49px;top:-20px;right:0}#awmInfoBox.xmas small{margin-right:45px}}

/* AWM Christmas Edition */
.awm-xmas-lights,.awm-xmas-trees,.awm-xmas-greeting,.awm-xmas-snow,.awm-xmas-branch{display:none;pointer-events:none}
body.awm-christmas .top .awm-xmas-lights{display:block;position:absolute;inset:0 0 auto;width:100%;height:28px;z-index:4;filter:drop-shadow(0 0 4px #ffc94a)}
body.awm-christmas .top .awm-xmas-trees{display:block;position:absolute;bottom:-4px;left:25%;width:18%;height:75%;z-index:2;opacity:.8}
body.awm-christmas .top .awm-xmas-greeting{display:block;position:absolute;left:65%;top:50%;transform:translate(-50%,-50%);z-index:5;text-align:center;color:#fff;font:bold italic clamp(15px,1.8vw,29px)/1.08 Georgia,serif;text-shadow:0 2px 6px #002c20;white-space:nowrap}
.awm-xmas-greeting b{color:#38ed8a}.awm-xmas-greeting span{display:block;font-size:.8em}
body.awm-christmas .top .awm-xmas-snow{display:block;position:absolute;inset:0;z-index:3;overflow:hidden}
.awm-xmas-snow i{position:absolute;top:-12px;border-radius:50%;background:#fff;box-shadow:0 0 4px #fff8;animation:awmSnowFall linear infinite}
@keyframes awmSnowFall{to{transform:translate(24px,165px)}}
body.awm-christmas .top:after{content:"";position:absolute;bottom:0;left:0;right:0;height:7px;z-index:4;background:linear-gradient(#fff,#c8e8ed);clip-path:polygon(0 35%,3% 5%,8% 55%,14% 25%,20% 65%,26% 20%,32% 45%,40% 15%,48% 60%,55% 25%,65% 55%,73% 10%,82% 50%,90% 15%,96% 50%,100% 20%,100% 100%,0 100%)}
body.awm-christmas #awmInfoBox .awm-xmas-branch{display:block;position:absolute;right:9px;top:-7px;width:210px;height:76px;z-index:2;filter:drop-shadow(0 3px 3px #0003)}
body.awm-christmas #awmInfoBox .awm-santa-hat{width:150px;height:112px;top:-52px;right:-5px;z-index:5;transform:rotate(19deg)}
body.awm-christmas #awmInfoBox{padding-right:230px}
body.awm-christmas #awmInfoBox small{margin-right:0}
body.awm-christmas #awmInfoBox .infoicon{flex-shrink:0}
@media(max-width:1100px){body.awm-christmas .top .awm-xmas-greeting{left:60%;font-size:20px}body.awm-christmas .top .awm-xmas-trees{left:30%;width:16%}}
@media(max-width:780px){body.awm-christmas .top .awm-xmas-greeting{left:50%;top:auto;bottom:8px;transform:translateX(-50%);font-size:15px}body.awm-christmas .top .awm-xmas-greeting span{display:inline}body.awm-christmas .top .awm-xmas-trees{display:none}body.awm-christmas #awmInfoBox .awm-santa-hat{width:88px;height:67px;top:-30px;right:0}body.awm-christmas #awmInfoBox .awm-xmas-branch{width:106px;height:42px;right:3px}body.awm-christmas #awmInfoBox{padding-right:112px}}
@media(max-width:420px){body.awm-christmas .top .awm-xmas-greeting{left:16px;transform:none;text-align:left;font-size:13px}body.awm-christmas #awmInfoBox{padding-right:74px}body.awm-christmas #awmInfoBox .awm-xmas-branch{width:70px}body.awm-christmas #awmInfoBox .awm-santa-hat{width:70px;height:55px;top:-24px}}
@media(prefers-reduced-motion:reduce){.awm-xmas-snow i{animation:none;top:var(--snow-y,30px)}}
</style></head><body>
<header class="top"><svg class="awm-xmas-lights" viewBox="0 0 1600 34" preserveAspectRatio="none" aria-hidden="true" focusable="false"><path d="M0 2 Q100 31 200 2 Q300 31 400 2 Q500 31 600 2 Q700 31 800 2 Q900 31 1000 2 Q1100 31 1200 2 Q1300 31 1400 2 Q1500 31 1600 2" fill="none" stroke="#9e8a4d" stroke-width="1.3"/><g><circle cx="12" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="12" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="12" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="37" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="37" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="37" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="62" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="62" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="62" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="87" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="87" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="87" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="112" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="112" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="112" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="137" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="137" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="137" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="162" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="162" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="162" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="187" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="187" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="187" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="212" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="212" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="212" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="237" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="237" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="237" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="262" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="262" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="262" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="287" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="287" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="287" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="312" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="312" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="312" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="337" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="337" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="337" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="362" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="362" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="362" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="387" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="387" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="387" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="412" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="412" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="412" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="437" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="437" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="437" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="462" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="462" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="462" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="487" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="487" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="487" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="512" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="512" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="512" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="537" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="537" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="537" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="562" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="562" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="562" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="587" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="587" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="587" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="612" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="612" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="612" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="637" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="637" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="637" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="662" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="662" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="662" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="687" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="687" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="687" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="712" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="712" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="712" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="737" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="737" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="737" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="762" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="762" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="762" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="787" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="787" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="787" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="812" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="812" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="812" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="837" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="837" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="837" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="862" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="862" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="862" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="887" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="887" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="887" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="912" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="912" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="912" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="937" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="937" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="937" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="962" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="962" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="962" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="987" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="987" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="987" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="1012" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1012" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1012" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="1037" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1037" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1037" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1062" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1062" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1062" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="1087" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1087" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1087" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1112" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1112" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1112" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="1137" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1137" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1137" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1162" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1162" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1162" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="1187" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1187" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1187" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="1212" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1212" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1212" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="1237" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1237" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1237" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1262" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1262" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1262" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="1287" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1287" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1287" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1312" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1312" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1312" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="1337" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1337" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1337" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1362" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1362" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1362" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="1387" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1387" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1387" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g><g><circle cx="1412" cy="9.2712" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1412" cy="9.2712" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1412" cy="8.2712" r="1.6" fill="#fffbe7"/></g><g><circle cx="1437" cy="14.74495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1437" cy="14.74495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1437" cy="13.74495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1462" cy="18.4062" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1462" cy="18.4062" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1462" cy="17.4062" r="1.6" fill="#fffbe7"/></g><g><circle cx="1487" cy="20.25495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1487" cy="20.25495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1487" cy="19.25495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1512" cy="20.2912" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1512" cy="20.2912" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1512" cy="19.2912" r="1.6" fill="#fffbe7"/></g><g><circle cx="1537" cy="18.51495" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1537" cy="18.51495" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1537" cy="17.51495" r="1.6" fill="#fffbe7"/></g><g><circle cx="1562" cy="14.926199999999998" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1562" cy="14.926199999999998" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1562" cy="13.926199999999998" r="1.6" fill="#fffbe7"/></g><g><circle cx="1587" cy="9.524949999999997" r="8" fill="#ffca41" opacity=".18"/><ellipse cx="1587" cy="9.524949999999997" rx="3" ry="4.5" fill="#ffe18a"/><circle cx="1587" cy="8.524949999999997" r="1.6" fill="#fffbe7"/></g></svg><svg class="awm-xmas-trees" viewBox="0 0 300 100" aria-hidden="true" focusable="false"><g transform="translate(30 49) scale(0.55)" fill="#d9f6ec" opacity=".83"><path d="M0 0 L-13 23 -6 21 -20 40 -10 37 -28 58 -13 54 -33 75 33 75 13 54 28 58 10 37 20 40 6 21 13 23 Z"/><rect x="-2" y="72" width="4" height="13"/></g><g transform="translate(76 17) scale(0.92)" fill="#d9f6ec" opacity=".83"><path d="M0 0 L-13 23 -6 21 -20 40 -10 37 -28 58 -13 54 -33 75 33 75 13 54 28 58 10 37 20 40 6 21 13 23 Z"/><rect x="-2" y="72" width="4" height="13"/></g><g transform="translate(120 35) scale(0.7)" fill="#d9f6ec" opacity=".83"><path d="M0 0 L-13 23 -6 21 -20 40 -10 37 -28 58 -13 54 -33 75 33 75 13 54 28 58 10 37 20 40 6 21 13 23 Z"/><rect x="-2" y="72" width="4" height="13"/></g><g transform="translate(158 4) scale(1.05)" fill="#d9f6ec" opacity=".83"><path d="M0 0 L-13 23 -6 21 -20 40 -10 37 -28 58 -13 54 -33 75 33 75 13 54 28 58 10 37 20 40 6 21 13 23 Z"/><rect x="-2" y="72" width="4" height="13"/></g><g transform="translate(210 27) scale(0.77)" fill="#d9f6ec" opacity=".83"><path d="M0 0 L-13 23 -6 21 -20 40 -10 37 -28 58 -13 54 -33 75 33 75 13 54 28 58 10 37 20 40 6 21 13 23 Z"/><rect x="-2" y="72" width="4" height="13"/></g><g transform="translate(254 46) scale(0.52)" fill="#d9f6ec" opacity=".83"><path d="M0 0 L-13 23 -6 21 -20 40 -10 37 -28 58 -13 54 -33 75 33 75 13 54 28 58 10 37 20 40 6 21 13 23 Z"/><rect x="-2" y="72" width="4" height="13"/></g></svg><div class="awm-xmas-snow" aria-hidden="true"><i style="left:7%;width:2px;height:2px;opacity:0.3;animation-duration:5s;animation-delay:-0s;--snow-y:0px"></i><i style="left:44%;width:3px;height:3px;opacity:0.43;animation-duration:6s;animation-delay:-3s;--snow-y:23px"></i><i style="left:81%;width:4px;height:4px;opacity:0.56;animation-duration:7s;animation-delay:-6s;--snow-y:46px"></i><i style="left:18%;width:5px;height:5px;opacity:0.69;animation-duration:8s;animation-delay:-9s;--snow-y:69px"></i><i style="left:55%;width:2px;height:2px;opacity:0.8200000000000001;animation-duration:9s;animation-delay:-0s;--snow-y:92px"></i><i style="left:92%;width:3px;height:3px;opacity:0.3;animation-duration:10s;animation-delay:-3s;--snow-y:115px"></i><i style="left:29%;width:4px;height:4px;opacity:0.43;animation-duration:11s;animation-delay:-6s;--snow-y:138px"></i><i style="left:66%;width:5px;height:5px;opacity:0.56;animation-duration:12s;animation-delay:-9s;--snow-y:21px"></i><i style="left:3%;width:2px;height:2px;opacity:0.69;animation-duration:5s;animation-delay:-0s;--snow-y:44px"></i><i style="left:40%;width:3px;height:3px;opacity:0.8200000000000001;animation-duration:6s;animation-delay:-3s;--snow-y:67px"></i><i style="left:77%;width:4px;height:4px;opacity:0.3;animation-duration:7s;animation-delay:-6s;--snow-y:90px"></i><i style="left:14%;width:5px;height:5px;opacity:0.43;animation-duration:8s;animation-delay:-9s;--snow-y:113px"></i><i style="left:51%;width:2px;height:2px;opacity:0.56;animation-duration:9s;animation-delay:-0s;--snow-y:136px"></i><i style="left:88%;width:3px;height:3px;opacity:0.69;animation-duration:10s;animation-delay:-3s;--snow-y:19px"></i><i style="left:25%;width:4px;height:4px;opacity:0.8200000000000001;animation-duration:11s;animation-delay:-6s;--snow-y:42px"></i><i style="left:62%;width:5px;height:5px;opacity:0.3;animation-duration:12s;animation-delay:-9s;--snow-y:65px"></i><i style="left:99%;width:2px;height:2px;opacity:0.43;animation-duration:5s;animation-delay:-0s;--snow-y:88px"></i><i style="left:36%;width:3px;height:3px;opacity:0.56;animation-duration:6s;animation-delay:-3s;--snow-y:111px"></i><i style="left:73%;width:4px;height:4px;opacity:0.69;animation-duration:7s;animation-delay:-6s;--snow-y:134px"></i><i style="left:10%;width:5px;height:5px;opacity:0.8200000000000001;animation-duration:8s;animation-delay:-9s;--snow-y:17px"></i><i style="left:47%;width:2px;height:2px;opacity:0.3;animation-duration:9s;animation-delay:-0s;--snow-y:40px"></i><i style="left:84%;width:3px;height:3px;opacity:0.43;animation-duration:10s;animation-delay:-3s;--snow-y:63px"></i><i style="left:21%;width:4px;height:4px;opacity:0.56;animation-duration:11s;animation-delay:-6s;--snow-y:86px"></i><i style="left:58%;width:5px;height:5px;opacity:0.69;animation-duration:12s;animation-delay:-9s;--snow-y:109px"></i><i style="left:95%;width:2px;height:2px;opacity:0.8200000000000001;animation-duration:5s;animation-delay:-0s;--snow-y:132px"></i><i style="left:32%;width:3px;height:3px;opacity:0.3;animation-duration:6s;animation-delay:-3s;--snow-y:15px"></i><i style="left:69%;width:4px;height:4px;opacity:0.43;animation-duration:7s;animation-delay:-6s;--snow-y:38px"></i><i style="left:6%;width:5px;height:5px;opacity:0.56;animation-duration:8s;animation-delay:-9s;--snow-y:61px"></i><i style="left:43%;width:2px;height:2px;opacity:0.69;animation-duration:9s;animation-delay:-0s;--snow-y:84px"></i><i style="left:80%;width:3px;height:3px;opacity:0.8200000000000001;animation-duration:10s;animation-delay:-3s;--snow-y:107px"></i><i style="left:17%;width:4px;height:4px;opacity:0.3;animation-duration:11s;animation-delay:-6s;--snow-y:130px"></i><i style="left:54%;width:5px;height:5px;opacity:0.43;animation-duration:12s;animation-delay:-9s;--snow-y:13px"></i><i style="left:91%;width:2px;height:2px;opacity:0.56;animation-duration:5s;animation-delay:-0s;--snow-y:36px"></i><i style="left:28%;width:3px;height:3px;opacity:0.69;animation-duration:6s;animation-delay:-3s;--snow-y:59px"></i><i style="left:65%;width:4px;height:4px;opacity:0.8200000000000001;animation-duration:7s;animation-delay:-6s;--snow-y:82px"></i><i style="left:2%;width:5px;height:5px;opacity:0.3;animation-duration:8s;animation-delay:-9s;--snow-y:105px"></i><i style="left:39%;width:2px;height:2px;opacity:0.43;animation-duration:9s;animation-delay:-0s;--snow-y:128px"></i><i style="left:76%;width:3px;height:3px;opacity:0.56;animation-duration:10s;animation-delay:-3s;--snow-y:11px"></i><i style="left:13%;width:4px;height:4px;opacity:0.69;animation-duration:11s;animation-delay:-6s;--snow-y:34px"></i><i style="left:50%;width:5px;height:5px;opacity:0.8200000000000001;animation-duration:12s;animation-delay:-9s;--snow-y:57px"></i></div><div class="awm-xmas-greeting">Wesołych Świąt<span>życzy <b>AWM</b></span></div><div class="brandbox"><div class="brand">PRZEGLĄD <b>AWM</b></div><div class="sub">PORTAL RZECZOZNAWCÓW</div></div><div class="slogan">Diagnostyka<br>Wycena<br>Pewność</div><button id="awmTopLogout" type="button" onclick="logout()" style="display:none;position:absolute;top:10px;right:14px;z-index:15;padding:8px 14px;background:#b6222b;color:#fff;border:1px solid #ff9d9d;border-radius:7px;font-size:12px;font-weight:700;cursor:pointer">⏻ WYLOGUJ</button><span id="awmWelcome" aria-live="polite">Witaj!</span></header>
<div class="awm-nav-bar">
  <button type="button" id="awmAppearanceGear" class="gearbtn" onclick="toggleAppearance()" aria-label="Ustawienia wyglądu" title="Ustawienia wyglądu" aria-controls="appearancePanel" style="display:none;align-items:center;justify-content:center">⚙</button>
  <a href="/warsztat" class="awm-workshop-icon" aria-label="Otwórz Warsztat" title="Warsztat"><svg viewBox="0 0 48 48" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><g transform="rotate(-43 24 24)"><path d="M20 18v16a4 4 0 0 0 8 0V18c4-2 5-8 1-12l-3 5h-4l-3-5c-4 4-3 10 1 12z"/><circle cx="24" cy="34" r="1.5"/></g><g transform="rotate(43 24 24)"><path d="M20 18v16a4 4 0 0 0 8 0V18c4-2 5-8 1-12l-3 5h-4l-3-5c-4 4-3 10 1 12z"/><circle cx="24" cy="34" r="1.5"/></g></svg></a>
  <a href="/warsztat#rejestrator" class="awm-recorder-icon" aria-label="Otwórz rejestrator głosowy Warsztatu" title="Rejestrator głosowy">🎙️</a>
  <div class="who" id="who"><span id="awmDesktopStatus" style="font-size:15px;color:#a13e3e;font-weight:700;font-style:italic;white-space:nowrap">● AWM OFFLINE</span></div>

  
</div>
<div class="watermark"><div class="car"></div><div class="awm">AWM</div><div class="wm-sub">DIAGNOSTYKA POJAZDÓW</div></div>
<main class="wrap"><section id="login" class="card login"><h2>Logowanie do AWM Portal</h2><input id="lu" placeholder="Login"><input id="lp" type="password" placeholder="Hasło"><button class="btn" onclick="login()">ZALOGUJ</button><p id="err"></p></section><section id="app" class="hidden"><div id="appearancePanel" class="appearance-panel"><div class="appearance"><label>Rozmiar kart</label><select id="cardSize" onchange="applyAppearance()"><option value="">Normalne</option><option value="compact">Małe</option><option value="largecards">Duże</option></select><label>Widok pojazdów</label><select id="layoutMode" onchange="applyAppearance()"><option value="">Lista — karty poziome</option><option value="tiles">Kafelki — obok siebie</option></select><span id="tileSizeWrap" class="tile-size-wrap"><label>Wielkość kafelków</label><select id="tileSize" onchange="applyAppearance()"><option value="tiles-small">Małe — więcej w rzędzie</option><option value="" selected>Normalne</option><option value="tiles-large">Duże — mniej w rzędzie</option></select></span><label>Czcionka</label><select id="fontSize" onchange="applyAppearance()"><option value="0.9">Mała</option><option value="1" selected>Normalna</option><option value="1.15">Duża</option></select><label>Kontrast</label><select id="theme" onchange="applyAppearance()"><option value="">Jasny</option><option value="darkmode">Ciemny</option><option value="bw">Czarno-biały</option><option value="highcontrast">Wysoki kontrast</option></select><div class="tile-settings open"><span class="tile-settings-title">Tekst kart / kafelków</span><button id="tbBold" onclick="setTileOpt('bold')">Pogrubiona</button><button id="tbItalic" onclick="setTileOpt('italic')">Kursywa</button><button onclick="setAlign('left')">Do lewej</button><button onclick="setAlign('center')">Wyśrodkuj</button><button onclick="setAlign('right')">Do prawej</button></div></div></div><div class="stats"><div class="stat"><div class="ico">▣</div><div><strong id="sc">0</strong><span>POJAZDÓW</span></div></div></div><div id="awmInfoBox" class="awminfo"><svg viewBox="0 0 220 78" aria-hidden="true" focusable="false" class="awm-xmas-branch"><g transform="translate(10 33) rotate(-4) scale(1.9)"><path d="M0 0 Q55 12 105 0" fill="none" stroke="#795333" stroke-width="2"/><path d="M0 0 l-13 -12 M0 0 l-17 13" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M6 1.6632935265420745 l-13 -15 M6 1.6632935265420745 l-17 16" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M12 3.2538931446064012 l-13 -18 M12 3.2538931446064012 l-17 19" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M18 4.702282018339785 l-13 -21 M18 4.702282018339785 l-17 13" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M24 5.945158603819153 l-13 -12 M24 5.945158603819153 l-17 16" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M30 6.928203230275509 l-13 -15 M30 6.928203230275509 l-17 19" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M36 7.608452130361228 l-13 -18 M36 7.608452130361228 l-17 13" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M42 7.956175162946186 l-13 -21 M42 7.956175162946186 l-17 16" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M48 7.956175162946187 l-13 -12 M48 7.956175162946187 l-17 19" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M54 7.608452130361229 l-13 -15 M54 7.608452130361229 l-17 13" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M60 6.92820323027551 l-13 -18 M60 6.92820323027551 l-17 16" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M66 5.945158603819156 l-13 -21 M66 5.945158603819156 l-17 19" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M72 4.702282018339786 l-13 -12 M72 4.702282018339786 l-17 13" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M78 3.2538931446064003 l-13 -15 M78 3.2538931446064003 l-17 16" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M84 1.6632935265420745 l-13 -18 M84 1.6632935265420745 l-17 19" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M90 9.797174393178826e-16 l-13 -21 M90 9.797174393178826e-16 l-17 13" stroke="#174c35" stroke-width="3" stroke-linecap="round"/></g><g transform="translate(40 38) rotate(12) scale(1.5)"><path d="M0 0 Q55 12 105 0" fill="none" stroke="#795333" stroke-width="2"/><path d="M0 0 l-13 -12 M0 0 l-17 13" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M6 1.6632935265420745 l-13 -15 M6 1.6632935265420745 l-17 16" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M12 3.2538931446064012 l-13 -18 M12 3.2538931446064012 l-17 19" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M18 4.702282018339785 l-13 -21 M18 4.702282018339785 l-17 13" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M24 5.945158603819153 l-13 -12 M24 5.945158603819153 l-17 16" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M30 6.928203230275509 l-13 -15 M30 6.928203230275509 l-17 19" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M36 7.608452130361228 l-13 -18 M36 7.608452130361228 l-17 13" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M42 7.956175162946186 l-13 -21 M42 7.956175162946186 l-17 16" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M48 7.956175162946187 l-13 -12 M48 7.956175162946187 l-17 19" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M54 7.608452130361229 l-13 -15 M54 7.608452130361229 l-17 13" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M60 6.92820323027551 l-13 -18 M60 6.92820323027551 l-17 16" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M66 5.945158603819156 l-13 -21 M66 5.945158603819156 l-17 19" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M72 4.702282018339786 l-13 -12 M72 4.702282018339786 l-17 13" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M78 3.2538931446064003 l-13 -15 M78 3.2538931446064003 l-17 16" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M84 1.6632935265420745 l-13 -18 M84 1.6632935265420745 l-17 19" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M90 9.797174393178826e-16 l-13 -21 M90 9.797174393178826e-16 l-17 13" stroke="#174c35" stroke-width="3" stroke-linecap="round"/></g><g transform="translate(65 49) rotate(-15) scale(1.35)"><path d="M0 0 Q55 12 105 0" fill="none" stroke="#795333" stroke-width="2"/><path d="M0 0 l-13 -12 M0 0 l-17 13" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M6 1.6632935265420745 l-13 -15 M6 1.6632935265420745 l-17 16" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M12 3.2538931446064012 l-13 -18 M12 3.2538931446064012 l-17 19" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M18 4.702282018339785 l-13 -21 M18 4.702282018339785 l-17 13" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M24 5.945158603819153 l-13 -12 M24 5.945158603819153 l-17 16" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M30 6.928203230275509 l-13 -15 M30 6.928203230275509 l-17 19" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M36 7.608452130361228 l-13 -18 M36 7.608452130361228 l-17 13" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M42 7.956175162946186 l-13 -21 M42 7.956175162946186 l-17 16" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M48 7.956175162946187 l-13 -12 M48 7.956175162946187 l-17 19" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M54 7.608452130361229 l-13 -15 M54 7.608452130361229 l-17 13" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M60 6.92820323027551 l-13 -18 M60 6.92820323027551 l-17 16" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M66 5.945158603819156 l-13 -21 M66 5.945158603819156 l-17 19" stroke="#174c35" stroke-width="3" stroke-linecap="round"/><path d="M72 4.702282018339786 l-13 -12 M72 4.702282018339786 l-17 13" stroke="#0b5336" stroke-width="3" stroke-linecap="round"/><path d="M78 3.2538931446064003 l-13 -15 M78 3.2538931446064003 l-17 16" stroke="#24764a" stroke-width="3" stroke-linecap="round"/><path d="M84 1.6632935265420745 l-13 -18 M84 1.6632935265420745 l-17 19" stroke="#36885a" stroke-width="3" stroke-linecap="round"/><path d="M90 9.797174393178826e-16 l-13 -21 M90 9.797174393178826e-16 l-17 13" stroke="#174c35" stroke-width="3" stroke-linecap="round"/></g><g fill="#c52226" stroke="#8e161c" stroke-width=".6"><circle cx="89" cy="33" r="5"/><circle cx="99" cy="38" r="5"/><circle cx="92" cy="44" r="4.5"/><circle cx="110" cy="31" r="4"/></g></svg><svg class="awm-santa-hat" aria-hidden="true" focusable="false" viewBox="0 0 120 90" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="awmHatRed" x1="0" y1="0" x2="0.8" y2="1"><stop stop-color="#ff4949"/><stop offset=".48" stop-color="#de1726"/><stop offset="1" stop-color="#8f0b19"/></linearGradient><linearGradient id="awmHatWhite" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#ffffff"/><stop offset=".65" stop-color="#fffdf8"/><stop offset="1" stop-color="#d8d8d8"/></linearGradient></defs><path d="M17 60 C28 46 34 15 57 9 C77 2 96 17 106 37 C95 30 88 27 81 30 C86 40 87 50 89 60 Z" fill="url(#awmHatRed)" stroke="#ae1523" stroke-width="1"/><path d="M27 51 C36 34 42 17 57 14" stroke="#ff8888" stroke-width="3" opacity=".55" fill="none" stroke-linecap="round"/><path d="M17 58 Q23 53 32 56 Q59 58 83 54 Q94 53 96 65 Q98 76 86 77 Q55 81 22 76 Q9 74 12 64 Q13 60 17 58Z" fill="url(#awmHatWhite)" stroke="#e0e0df" stroke-width="1"/><circle cx="106" cy="38" r="11" fill="url(#awmHatWhite)" stroke="#e1e1e1" stroke-width="1"/></svg><div class="infoicon">ⓘ</div><div><b>INFORMACJE OD AWM</b><p id="awmInfoText">Brak nowych informacji.</p></div><small id="awmInfoDate"></small></div><div class="toolbar"><div class="searchbox" style="grid-row:2"><input id="q" class="search" placeholder="Szukaj: marka, model, VIN, rejestracja, klient..."></div><button class="btn searchbtn" style="grid-row:2" onclick="render()">⌕ &nbsp;Szukaj</button><div class="questionbox"><div class="questionhead" onclick="toggleQuestionEditor()">✉ &nbsp;ZADAJ ZAPYTANIE <small>W BUDOWIE</small></div><div id="questionEditor" class="questioneditor"><input id="questionName" class="questionname" maxlength="80" placeholder="Twoje imię, np. Marcin"><textarea id="questionText" placeholder="Wpisz treść zapytania..."></textarea><div style="display:flex;gap:10px;align-items:center;margin-top:10px"><button class="btn" type="button" onclick="sendQuestion()">WYŚLIJ</button><span id="questionStatus" class="questionnote"></span></div></div></div><button class="btn ghost filterbtn" style="grid-column:3;grid-row:2" onclick="logout()">Wyloguj</button></div><div id="list"></div></section></main><footer style="max-width:1180px;margin:20px auto;padding:16px 22px;font-size:12px;line-height:1.55;color:#3d554b;text-align:center;border-top:1px solid #c1d2ca"><strong>AWM PORTAL — SYSTEM OGRANICZONEGO DOSTĘPU</strong><p>Portal firmy Automechanika Wojciech Maniowski służy wyłącznie do wymiany dokumentacji technicznej z upoważnionymi rzeczoznawcami i współpracownikami. Dokumenty mogą zawierać informacje poufne i dane osobowe chronione przepisami RODO. Nieuprawniony dostęp, kopiowanie, modyfikowanie i rozpowszechnianie dokumentacji są zabronione. Podejrzenie naruszenia bezpieczeństwa należy niezwłocznie zgłosić administratorowi.</p><small>© 2026 Automechanika Wojciech Maniowski</small></footer><div id="aiModal" class="aimodal"><div class="aipanel"><div class="aihead"><h2>▣ WYCENA AI <span>AWM</span> <small class="aibadge">Wersja beta</small></h2><button class="aiclose" onclick="closeAI()">×</button></div><div id="aiBody"></div></div></div><div id="docModal" class="docmodal"><div class="docbox"><div class="dochead"><strong id="docTitle">Podgląd dokumentu</strong><div><a id="docDownload" class="docdownload">Pobierz</a><button type="button" class="docclose" onclick="closeDoc()">×</button></div></div><iframe id="docFrame" title="Podgląd dokumentu"></iframe><div class="docfallback">PDF i pliki obsługiwane przez przeglądarkę otwierają się tutaj. Dla pozostałych użyj „Pobierz”.</div></div></div><div id=modal class=modal onclick=closePic(event)><span class=close onclick=closePic(event)>×</span><span class="nav prev" onclick=stepPic(-1,event)>‹</span><img id=bigpic><span class="nav next" onclick=stepPic(1,event)>›</span></div>
<script>
async function confirmVehicleCollected(id){
 const v=V.find(x=>String(x.id)===String(id));if(!v)return;
 const desc=[v.marka,v.model].filter(Boolean).join(' ')+' / '+(v.rej||'bez rejestracji');
 if(!confirm('Potwierdzić pobranie dokumentacji pojazdu '+desc+'?'))return;
 try{
  const [r,x]=await j('/api/vehicles/'+encodeURIComponent(id)+'/collected',{method:'POST'});
  if(!r.ok)throw Error(x.error||'Nie udało się wysłać potwierdzenia');
  alert('Potwierdzenie wysłane do administratora AWM. Pojazd pozostaje opublikowany.');
 }catch(err){alert('Nie wysłano potwierdzenia: '+err.message)}
}
function toggleQuestionEditor(){document.getElementById('questionEditor')?.classList.toggle('on')}
function awmSeasonalDecor(){const box=document.getElementById('awmInfoBox');if(!box)return;const month=new Intl.DateTimeFormat('en-US',{timeZone:'Europe/Warsaw',month:'numeric'}).format(new Date());box.classList.toggle('xmas',month==='12');document.body.classList.toggle('awm-christmas',month==='12')}awmSeasonalDecor();setInterval(awmSeasonalDecor,60000);
async function loadAwmInfo(){try{let[r,x]=await j('/api/announcements/latest'),b=document.getElementById('awmInfoBox'),p=document.getElementById('awmInfoText'),a=x.announcements||[];if(r.ok&&a.length){let urgent=a.filter(v=>v.important), normal=a.filter(v=>!v.important);let firstUrgent=urgent.length?'<div class="awm-urgent-full"><div class="awm-col-title urgent">⚠ PILNE</div><div class="awm-important"><div class="awm-track"><span>⚠ '+e(urgent[0].text||'')+'</span></div></div></div>':'';let normalHtml=normal.map(v=>'<div class="awm-normal-item"><span>'+e(v.created||'')+'</span><br><div class="awm-msg">'+e(v.text||'').replace(/\\n/g,'<br>')+'</div></div>').join('');p.innerHTML=firstUrgent+'<div class="awm-normal-full">'+normalHtml+'</div>';document.getElementById('awmInfoDate').textContent=a.length+' info';b?.classList.add('active')}else if(r.ok&&x.text){p.textContent=x.text;document.getElementById('awmInfoDate').textContent=x.created||'';b?.classList.add('active')}else{p.textContent='Brak nowych informacji.';document.getElementById('awmInfoDate').textContent='';b?.classList.remove('active')}}catch(e){}};setTimeout(loadAwmInfo,100);
async function sendQuestion(){let t=document.getElementById('questionText').value.trim(),s=document.getElementById('questionStatus');if(!t){s.textContent='Wpisz treść zapytania.';return}let[r,x]=await j('/api/questions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:t,name:(document.getElementById('questionName')?.value||'').trim()})});if(r.ok){s.textContent='✓ Wysłano';document.getElementById('questionText').value=''}else s.textContent=x.error||'Błąd wysyłania'}
function toggleAppearance(){document.getElementById('appearancePanel')?.classList.toggle('open')}let tileCfg={bold:false,italic:false,align:'left'};function toggleTileSettings(){document.getElementById('tileSettings')?.classList.toggle('open')}function applyTileCfg(){document.body.classList.toggle('tile-bold',!!tileCfg.bold);document.body.classList.toggle('tile-italic',!!tileCfg.italic);document.body.classList.remove('tile-left','tile-center','tile-right');document.body.classList.add('tile-'+(tileCfg.align||'left'));document.getElementById('tbBold')?.classList.toggle('on',!!tileCfg.bold);document.getElementById('tbItalic')?.classList.toggle('on',!!tileCfg.italic);localStorage.setItem('awmTileCfg',JSON.stringify(tileCfg))}function setTileOpt(k){tileCfg[k]=!tileCfg[k];applyTileCfg()}function setAlign(a){tileCfg.align=a;applyTileCfg()}function restoreTileCfg(){try{tileCfg=Object.assign(tileCfg,JSON.parse(localStorage.getItem('awmTileCfg')||'{}'))}catch(e){}applyTileCfg()}function applyAppearance(){let cs=document.getElementById('cardSize')?.value||'';let lm=document.getElementById('layoutMode')?.value||'';let ts=document.getElementById('tileSize')?.value||'';let fs=document.getElementById('fontSize')?.value||'1';let th=document.getElementById('theme')?.value||'';document.body.classList.remove('compact','largecards','tiles','tiles-small','tiles-large','darkmode','bw','highcontrast');if(lm==='tiles'){document.body.classList.add('tiles');if(ts)document.body.classList.add(ts)}else if(cs)document.body.classList.add(cs);let tw=document.getElementById('tileSizeWrap');if(tw)tw.style.display=lm==='tiles'?'contents':'none';let csEl=document.getElementById('cardSize');if(csEl)csEl.disabled=lm==='tiles';if(th)document.body.classList.add(th);document.documentElement.style.setProperty('--ui-scale',fs);localStorage.setItem('awmAppearance',JSON.stringify({cs,lm,ts,fs,th}))}function restoreAppearance(){try{let x=JSON.parse(localStorage.getItem('awmAppearance')||'{}');if(x.cs==='tiles'){x.lm='tiles';x.cs=''}if(x.cs!==undefined&&document.getElementById('cardSize'))document.getElementById('cardSize').value=x.cs;if(x.lm&&document.getElementById('layoutMode'))document.getElementById('layoutMode').value=x.lm;if(x.ts!==undefined&&document.getElementById('tileSize'))document.getElementById('tileSize').value=x.ts;if(x.fs&&document.getElementById('fontSize'))document.getElementById('fontSize').value=x.fs;if(x.th&&document.getElementById('theme'))document.getElementById('theme').value=x.th;applyAppearance()}catch(e){}}document.addEventListener('DOMContentLoaded',()=>{restoreAppearance();restoreTileCfg()});
let V=[];const $=x=>document.getElementById(x);async function j(u,o){let r=await fetch(u,o);let x={};try{x=await r.json()}catch(e){}return[r,x]}
function alignAwmStatusToWelcome(){
  const greeting=$('awmWelcome'),label=$('awmDesktopStatus'),group=$('who'),bar=document.querySelector('.awm-nav-bar');
  if(!greeting||!label||!group||!bar||greeting.style.display==='none')return;
  const gr=greeting.getBoundingClientRect(),br=bar.getBoundingClientRect(),lr=label.getBoundingClientRect();
  if(!gr.width||!lr.width)return;
  // Wyrównanie środków tekstów, nie tylko prawej krawędzi.
  const rightMargin=br.right-(gr.left+gr.width/2)-lr.width/2;
  group.style.marginRight=Math.max(8,Math.min(br.width-lr.width-16,rightMargin))+'px';
}
window.addEventListener('resize',()=>requestAnimationFrame(alignAwmStatusToWelcome));
async function refreshWelcome(){try{const r=await fetch('/api/me',{cache:'no-store'});if(!r.ok)return;const x=await r.json();const welcome=$('awmWelcome');if(welcome&&x.user){welcome.textContent=x.user.display_name?'Witaj, '+x.user.display_name:'Witaj!';welcome.style.display='block';requestAnimationFrame(alignAwmStatusToWelcome)}}catch(err){/* Keep previous greeting when offline. */}}
async function boot(){let[r,x]=await j('/api/me');if(x.user){const welcome=$('awmWelcome');if(welcome){welcome.textContent=x.user.display_name?'Witaj, '+x.user.display_name:'Witaj!';welcome.style.display='block';requestAnimationFrame(alignAwmStatusToWelcome)}$('login').classList.add('hidden');$('app').classList.remove('hidden');$('awmTopLogout').style.display='block';$('awmAppearanceGear').style.display='inline-flex';refreshAwmDesktopPresence();setInterval(refreshAwmDesktopPresence,20000);setInterval(refreshWelcome,20000);load()}else{$('who').textContent='AWM PORTAL';$('awmTopLogout').style.display='none';$('awmAppearanceGear').style.display='none'}}
async function refreshAwmDesktopPresence(){try{const r=await fetch('/api/awm-desktop/status',{cache:'no-store'});if(!r.ok)throw Error('status');const x=await r.json();const el=$('awmDesktopStatus');if(!el)return;el.textContent=x.online?'● AWM ONLINE':'● AWM OFFLINE';el.style.color=x.online?'#08794d':'#a13e3e'}catch(err){let el=$('awmDesktopStatus');if(el){el.textContent='● AWM OFFLINE';el.style.color='#a13e3e'}}requestAnimationFrame(alignAwmStatusToWelcome)}
async function login(){let[r,x]=await j('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({login:$('lu').value,password:$('lp').value})});if(r.ok)location.reload();else $('err').textContent=x.error||'Błąd logowania'}
async function logout(){await fetch('/api/logout',{method:'POST'});location.reload()}
async function load(){let[r,x]=await j('/api/vehicles');V=Array.isArray(x)?x:[];$('sc').textContent=V.length;render()}
function e(s){return String(s||'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]))}
function aiReqKey(v){return 'awm_ai_req_'+String(v.vin||v.id||'')}async function requestAI(id){let v=V.find(x=>String(x.id)===String(id));if(!v)return;let k=aiReqKey(v);localStorage.setItem(k,'working');localStorage.setItem(k+'_started',String(Date.now()));render();try{let[r,x]=await j('/api/vehicles/'+encodeURIComponent(id)+'/quick-valuation',{method:'POST'});if(!r.ok)throw new Error(x.error||'request failed');localStorage.setItem(k,x.status==='current'?'current':'ready');localStorage.removeItem(k+'_started');await load();if(x.status==='current')setTimeout(()=>{localStorage.setItem(k,'idle');render()},1100)}catch(err){localStorage.setItem(k,'error');localStorage.removeItem(k+'_started');render()}}
function aiReq(v){let k=aiReqKey(v),st=localStorage.getItem(k)||'idle',started=Number(localStorage.getItem(k+'_started')||0);if(st==='working'&&(!started||Date.now()-started>60000)){st='error';localStorage.setItem(k,'error');localStorage.removeItem(k+'_started')}if(st==='working')return `<button class="a aireqbtn working" disabled title="Serwer wykonuje rzeczywistą wycenę"><span class="hourglass">⌛</span><span>WYCENA W TOKU</span></button>`;if(st==='current')return `<button class="a aireqbtn current" disabled><span>✓ WARTOŚĆ AKTUALNA</span></button>`;if(st==='ready')return `<button class="a aireqbtn current" onclick="requestAI('${e(v.id)}')" title="Wycena gotowa — kliknij, aby sprawdzić ponownie"><span>✓ WYCENA GOTOWA</span></button>`;if(st==='error'){setTimeout(()=>{if(localStorage.getItem(k)==='error'){localStorage.setItem(k,'idle');render()}},1200);return `<button class="a aireqbtn" disabled title="Nie udało się wykonać wyceny"><span>⚠ PONÓW WYCENĘ</span></button>`};return `<button class="a aireqbtn" onclick="requestAI('${e(v.id)}')" title="Uruchom rzeczywistą wycenę AI"><span class="hourglass">⌛</span><span>PROŚBA O WYCENĘ</span></button>`}function driveTag(v){
 let s=((v.typ_pojazdu||v.typ_napedu||v.naped||v.fuel||v.paliwo||'')+' '+(v.marka||'')+' '+(v.model||'')).toLowerCase();
 if(/phev|plug[- ]?in/.test(s)) return '🔌⚡ HYBRYDA PLUG-IN';
 if(/hybryd|hybrid|hev/.test(s)) return '⚡ HYBRYDA';
 if(/elektr|electric|\bev\b|tesla/.test(s)) return '🔌 POJAZD ELEKTRYCZNY';
 return '⛽ POJAZD SPALINOWY';
}
function render(){let s=($('q').value||'').toLowerCase();let a=V.filter(v=>JSON.stringify(v).toLowerCase().includes(s));$('list').innerHTML=a.map(v=>{let b=k=>{if(k==='wycena_ai'){if(v.show_wycena_ai===false||v.show_wycena_ai===0)return '';let d=v.docs.find(d=>d.kind==='wycena_ai'),vin=String(v.vin||'').toUpperCase(),base={'W1V9076351P430601':108000,'WAUZZZGY2NA027731':110000,'JTNB23HK003139274':80000,'JTNB23HK703108975':61000}[vin],repair={'WAUZZZGY2NA027731':14812}[vin]||0,mv=base?Math.max(0,base-repair):0;return `<button class="a gold aivalbtn" onclick="openAI('${e(v.id)}')"><span>WYCENA AI</span>${mv?`<small>${Number(mv).toLocaleString('pl-PL')} zł</small>`:''}</button>`;}if((k==='opis'&&(v.show_opis===false||v.show_opis===0))||(k==='wycena'&&(v.show_wycena===false||v.show_wycena===0))||(k==='raport'&&(v.show_raport===false||v.show_raport===0))||(k==='soh'&&(v.show_soh===false||v.show_soh===0)))return '';let d=v.docs.find(d=>d.kind===k);if((k==='soh'||k==='opis_2life')&&!d)return '';let pv=(k==='opis'?v.docs.find(x=>x.kind==='opis_pdf'):null);if(!d)return `<div class="a docempty">${k==='opis'?'OPIS':k==='raport'?'RAPORT DIAG':k==='soh'?'RAPORT SOH':k==='opis_2life'?'OPIS 2LIFE':'WYCENA'}<br><small>BRAK DOKUMENTU</small></div>`;return `<button class="a ${k==='opis'?'blue':k==='wycena'?'green':k==='raport'?'dark':k==='soh'?'dark':k==='opis_2life'?'green':''}" onclick="${k==='opis_2life'?`window.location.href='/file/${d.id}?download=1'`:`openDoc(${pv?pv.id:d.id},'${e(d.name||k)}',${d.id})`}">${k==='opis'?'OPIS':k==='wycena'?'WYCENA':k==='soh'?'RAPORT SOH':k==='opis_2life'?'POBIERZ OPIS 2LIFE':'RAPORT DIAG'}</button>`};let pc=(v.photos||[]).length;return `<div class="row"><div class="picwrap">${v.photo?`<img class="pic" src="/file/${v.photo}" onclick="openPic('${e(v.id)}')" title="Kliknij, aby powiększyć">`:'<div class="pic"></div>'}${pc?`<span class="photocount">▧ ${pc}</span>`:''}</div><div><div class="vtitle"><b>${e(v.marka)} ${e(v.model)}</b><span class="awm-published-tag">Data publikacji: ${e(String(v.published_at||v.aktualizacja||v.updated||'—').replace('T',' ').slice(0,16))}</span></div><div class="details"><div><div class="label">Rok</div><div class="val">${e(v.rok||'—')}</div></div><div><div class="label">Przebieg</div><div class="val">${e(v.przebieg||'—')} km</div></div><div><div class="label">Rejestracja</div><div class="val">${e(v.rejestracja||v.rej||'—')}</div></div><div><div class="label">VIN</div><div class="val">${e(v.vin||'—')}</div></div></div><div class="tags"><span class="tag">${driveTag(v)}</span></div></div><div class="actions">${b('opis')}${b('raport')}${b('opis_2life')}<button class="a green" type="button" onclick="confirmVehicleCollected('${e(v.id)}')">✓ POJAZD POBRANY</button></div></div>`}).join('')||'<div class="card empty">Brak udostępnionych pojazdów.</div>'}
async function openAI(id){
 let v=V.find(x=>String(x.id)===String(id));if(!v)return;
 let img=v.photo?'/file/'+v.photo:'',has=k=>v.docs.some(d=>d.kind===k),doc=v.docs.find(d=>d.kind==='wycena_ai'),q=null;
 if(doc){try{let r=await fetch('/file/'+doc.id);if(r.ok)q=await r.json()}catch(_e){}}
 // Bazowe ceny gieldowe AI NETTO ustalone z aktualnych ofert porownawczych.
 const marketAI={
  'WF0GXXGBBGBJ67107':25000,
  'TMBJJ73T8F9017677':25000,
  'W1V9076351P430601':108000,
  'WAUZZZGY2NA027731':110000,
  'JTNB23HK003139274':80000,
  'JTNB23HK703108975':61000
 };
 if(!q&&marketAI[String(v.vin||'').toUpperCase()]){let vin=String(v.vin||'').toUpperCase(),m=marketAI[vin],repair={'WAUZZZGY2NA027731':14812}[vin]||0;q={base_value:m,correction_pct:0,correction_amount:repair,final_value:Math.max(0,m-repair),reason:repair?'Automatyczna Korekta AWM z kosztów napraw w WYCENIE. Materiały eksploatacyjne nie są odejmowane.':'',price_type:'NETTO'};if(String(v.vin||'').toUpperCase()==='TMBJJ73T8F9017677')q.market_note='Wartość giełdową określono na podstawie analizy aktualnych ofert porównywalnych pojazdów z 2015 r. Przy doborze uwzględniono przede wszystkim rok produkcji i przebieg zbliżony do 408 500 km. W przeanalizowanej próbie widoczne były m.in. egzemplarze z przebiegami ok. 387 500 km, 430 000 km i 439 000 km, oferowane za ok. 30 000–35 000 zł brutto. Po uwzględnieniu poziomu cen ofertowych przyjęto 25 000 zł NETTO jako uzasadniony punkt odniesienia. Cena giełdowa AI nie uwzględnia indywidualnego stanu technicznego badanego egzemplarza; stan pojazdu uwzględniany jest oddzielnie poprzez Korektę AWM.';}if(String(v.vin||'').toUpperCase()==='WF0GXXGBBGBJ67107')q.market_note='Wartość giełdową określono na podstawie analizy aktualnych ofert Forda Mondeo z 2011 r., ze szczególnym uwzględnieniem egzemplarzy o przebiegu zbliżonym do 235 560 km. W ofertach porównawczych widoczne są m.in. samochody z przebiegami ok. 221–258 tys. km w cenach ok. 18 900–27 900 zł brutto. Po odrzuceniu ofert skrajnych i uwzględnieniu zbliżonego rocznika oraz przebiegu przyjęto 25 000 zł NETTO jako bazową cenę giełdową AI. Cena ta nie uwzględnia indywidualnego stanu technicznego badanego egzemplarza; jego stan jest uwzględniany oddzielnie poprzez Korektę AWM.';if(String(v.vin||'').toUpperCase()==='W1V9076351P430601')q.market_note='Wycena rynkowa AI: przeanalizowano 6 aktualnych ofert Mercedes-Benz Sprinter z rocznika 2022, a do ustalenia punktu odniesienia wybrano oferty najbardziej zbliżone rokiem i przebiegiem do 126 907 km. Najbliższy porównywalny Sprinter 317 CDI z przebiegiem 121 000 km był oferowany za 132 705 zł brutto; w próbie występowały także egzemplarze o przebiegach 106 000, 151 000 i 170 000 km, przy czym różnice wersji nadwozia i zabudowy traktowano jako czynnik ograniczający porównywalność. Reprezentatywną wartość giełdową przyjęto na poziomie ok. 132 840 zł brutto. Zgodnie z metodologią AWM wartość brutto podzielono przez 1,23, co daje 108 000 zł NETTO. Cena giełdowa AI nie uwzględnia indywidualnego stanu technicznego badanego pojazdu; stan pojazdu uwzględniany jest oddzielnie poprzez Korektę AWM.';if(String(v.vin||'').toUpperCase()==='WAUZZZGY2NA027731')q.market_note='Wycena rynkowa AI: przeanalizowano aktualne oferty Audi RS3 2.5 TFSI 400 KM z lat 2019–2020, ze szczególnym naciskiem na egzemplarze o wysokim przebiegu zbliżonym do 165 272 km. Najbliższe porównania obejmują m.in. auto z 2020 r. i przebiegiem 153 000 km za 125 000 zł brutto oraz auto z 2019 r. i przebiegiem 150 000 km za 135 000 zł brutto. Egzemplarze 2020 z wyraźnie niższymi przebiegami 63–86 tys. km są oferowane około 149 900 zł brutto i stanowią górny punkt odniesienia. Po uwzględnieniu wysokiego przebiegu badanego pojazdu przyjęto reprezentatywną wartość giełdową 129 150 zł brutto. Zgodnie z metodologią AWM wartość brutto podzielono przez 1,23, co daje 105 000 zł NETTO. Cena giełdowa AI nie uwzględnia indywidualnego stanu technicznego pojazdu; jest on rozliczany oddzielnie przez Korektę AWM.';
 let money=n=>Number(n||0).toLocaleString('pl-PL',{maximumFractionDigits:0})+' zł';
 let base=q?Number(q.base_value||0):0,pct=q?Number(q.correction_pct||0):0,cut=base*pct/100,final=q?Number(q.final_value||base-cut):0;
 document.getElementById('aiBody').innerHTML=`<div class="aigrid"><aside class="aiveh">${img?`<img src="${img}">`:'<div style="height:170px;background:#e9efec;border-radius:9px"></div>'}<h3>${e(v.marka)} ${e(v.model)}</h3><div class="aikv"><div>VIN</div><div>${e(v.vin||'—')}</div><div>Rejestracja</div><div>${e(v.rej||'—')}</div><div>Rok</div><div>${e(v.rok||'—')}</div><div>Przebieg</div><div>${e(v.przebieg||'—')} km</div></div></aside><section class="aicontent"><div class="aimetrics"><div class="aimetric">CENA GIEŁDOWA AI NETTO<b>${q?money(base):'—'}</b><small>model • rok • przebieg • rynek</small></div><div class="aimetric red">KOREKTA AWM<b>${q?pct+'%':'—'}</b><small>${q&&pct?'- '+money(cut):'ustalana po przeglądzie'}</small></div><div class="aimetric">UZASADNIENIE<b style="font-size:15px">${q&&q.reason?e(q.reason):'—'}</b><small>stan konkretnego pojazdu</small></div><div class="aimetric">WARTOŚĆ PO KOREKCIE<b>${q?money(final):'—'}</b><small>NETTO</small></div></div><div class="aivalue"><div><b>WARTOŚĆ SZACUNKOWA AWM NETTO</b><br><small>Cena giełdowa AI ${q?money(base):'—'} ${q&&pct?'− korekta AWM '+pct+'%':''}</small></div><strong>${q?money(final):'— zł'}</strong></div><div class="aibodygrid"><div class="aibox"><h3>Dane dostępne do analizy</h3><div class="aifact"><span>Opis / kontrola pojazdu</span><b>${has('opis')?'✓ dostępny':'— brak'}</b></div><div class="aifact"><span>Raport diagnostyczny</span><b>${has('raport')?'✓ dostępny':'— brak'}</b></div><div class="aifact"><span>Wycena / koszty</span><b>${has('wycena')?'✓ dostępna':'— brak'}</b></div><div class="aifact"><span>Zdjęcia</span><b>${(v.photos||[]).length} szt.</b></div></div><div class="aibox"><h3>KOSZTORYS WYCENY</h3><div class="aiplaceholder">${q?'<b>Cena giełdowa AI: '+money(base)+' NETTO</b><br>Korekta AWM: '+pct+'%'+(pct?' (− '+money(cut)+')':'')+'<br><b>Wartość szacunkowa: '+money(final)+' NETTO</b>'+(q.reason?'<br><br>Powód korekty: '+e(q.reason):'')+(q.market_note?'<br><br><b>METODOLOGIA I UZASADNIENIE WYCENY AI</b><br>'+e(q.market_note):''):'Brak zapisanej wyceny AI.'}</div></div></div></section></div>`;
 document.getElementById('aiModal').classList.add('on')
}
function closeAI(){document.getElementById('aiModal').classList.remove('on')}
async function openDoc(id,name,downloadId){let url='/file/'+id;document.getElementById('docTitle').textContent=name||'Podgląd dokumentu';document.getElementById('docDownload').href='/file/'+(downloadId||id)+'?download=1';let frame=document.getElementById('docFrame');let low=String(name||'').toLowerCase();frame.src=low.endsWith('.pdf')?(url+'#page=1&zoom=page-width&view=FitH&toolbar=1'):low.match(/\.(png|jpg|jpeg|webp|gif)$/)?url:'/preview/'+id;document.getElementById('docModal').classList.add('on');try{frame.scrollTop=0;frame.contentWindow&&frame.contentWindow.scrollTo(0,0)}catch(e){}}function closeDoc(){document.getElementById('docModal').classList.remove('on');document.getElementById('docFrame').src='about:blank'}
let PV=[],PI=0;function openPic(id){let v=V.find(x=>String(x.id)===String(id));PV=(v&&v.photos)||[];if(!PV.length&&v&&v.photo)PV=[v.photo];PI=0;if(PV.length){$('bigpic').src='/file/'+PV[0];$('modal').classList.add('on')}}function stepPic(n,ev){if(ev)ev.stopPropagation();if(!PV.length)return;PI=(PI+n+PV.length)%PV.length;$('bigpic').src='/file/'+PV[PI]}function closePic(ev){if(ev&&ev.target&&ev.target.id==='bigpic')return;$('modal').classList.remove('on');$('bigpic').src=''}document.addEventListener('keydown',e=>{if(!$('modal').classList.contains('on'))return;if(e.key==='Escape')closePic();if(e.key==='ArrowLeft')stepPic(-1);if(e.key==='ArrowRight')stepPic(1)});$('q').oninput=render;boot();
</script></body></html>'''

@app.get('/')
def home(): return Response(HTML, mimetype='text/html')
@app.get('/health')
def health(): return jsonify(ok=True, version='5.3-v49-premium-ui')
@app.get('/api/me')
def me():
    user=session.get('user')
    if not user:
        return jsonify(user=None)
    result=dict(user)
    login=str(result.get('login') or '')
    # Etykiety rzeczoznawcow zarzadzane z aplikacji AWM PRO.
    label=''
    try:
        con=sqlite3.connect(str(Path(DATA)/'access_log.db'),timeout=5)
        try:
            row=con.execute("SELECT label FROM reviewer_labels WHERE login=?",(login,)).fetchone()
            if row: label=str(row[0] or '').strip()
        finally: con.close()
    except sqlite3.OperationalError:
        pass
    # Najpierw imie nadane przez administratora w AWM.
    # Nazwy domyslne maja zastosowanie tylko do trzech ustalonych kont.
    known_names={'marca':'Marcin','domin':'Dominik','tobik':'Tobiasz','tobi':'Tobiasz','awm':'Wojciech'}
    display_name=label or known_names.get(login.casefold(),'')
    result['display_name']=display_name[:100]
    return jsonify(user=result)
@app.post('/api/login')
def login():
    x=request.get_json(silent=True) or {}; c=db(); r=c.execute('select * from users where login=?',(x.get('login',''),)).fetchone(); c.close()
    if not r or r['role'] in ('disabled','admin_disabled') or not okp(x.get('password',''),r['pass']): return jsonify(error='Błędny login lub hasło'),401
    session['user']={'id':r['id'],'login':r['login'],'role':r['role']}; return jsonify(ok=True)
@app.post('/api/logout')
def logout(): session.clear(); return jsonify(ok=True)
@app.get('/api/vehicles')
def vehicles():
    if not session.get('user'): return jsonify(error='login'),401
    c=db(); out=[]
    for r in c.execute('select * from vehicles where active=1 order by updated desc'):
        x=dict(r); ds=[dict(d) for d in c.execute('select id,kind,name from docs where vehicle_id=? order by id desc',(r['id'],))]; ds=[d for d in ds if d['kind'] not in ('opis','opis_pdf','wycena','raport','soh','wycena_ai','opis_2life') or (d['kind']=='opis' and r['show_opis']) or (d['kind']=='wycena' and r['show_wycena']) or (d['kind']=='raport' and r['show_raport']) or (d['kind']=='wycena_ai' and r['show_wycena_ai'])]; seen=set(); clean=[]
        for d in ds:
            if d['kind'] in ('opis','wycena','raport','wycena_ai'):
                if d['kind'] in seen: continue
                seen.add(d['kind'])
            clean.append(d)
        ds=clean; x['docs']=ds; x['photos']=[d['id'] for d in ds if d['kind']=='photo']; x['photo']=next((d['id'] for d in ds if d['kind']=='thumb'),None) or next(iter(x['photos']),None); out.append(x)
    c.close(); return jsonify(out)
def _doc_path(r):
    if not r: return None
    p=Path(r['path']) if r['path'] else None
    if p and p.is_file(): return p
    # Recover stale DB paths. Older desktop builds could leave a DB row while the file
    # was saved under another generated prefix in the vehicle directory.
    d=FILES/str(r['vehicle_id'])
    if d.is_dir():
        want=safe(r['name']).lower()
        def norm(n):
            n=safe(n).lower()
            return n.split('_',1)[-1] if '_' in n else n
        files=[x for x in d.rglob('*') if x.is_file()]
        exact=[x for x in files if x.name.lower()==want or x.name.lower().endswith('_'+want) or norm(x.name)==want]
        if exact:
            q=max(exact,key=lambda x:x.stat().st_mtime)
            try:
                c=db(); c.execute('update docs set path=? where id=?',(str(q),r['id'])); c.commit(); c.close()
            except Exception: pass
            return q
    return None

@app.get('/api/doc-status/<int:i>')
def doc_status(i):
    if not session.get('user'): return jsonify(error='login'),401
    c=db(); r=c.execute('select * from docs where id=?',(i,)).fetchone(); c.close()
    p=_doc_path(r)
    return jsonify(ok=bool(p),id=i,name=(r['name'] if r else None),kind=(r['kind'] if r else None),size=(p.stat().st_size if p else 0))

@app.get('/preview/<int:i>')
def preview(i):
    if not session.get('user'): return jsonify(error='login'),401
    c=db(); r=c.execute('select * from docs where id=?',(i,)).fetchone(); c.close()
    p=_doc_path(r)
    if not r or not p: return Response('<!doctype html><meta charset="utf-8"><div style="font:16px Segoe UI;padding:30px">Nie znaleziono pliku dokumentu na serwerze. Wyślij dokument ponownie z programu AWM.</div>',status=404,mimetype='text/html')
    ext=p.suffix.lower()
    if ext in ('.pdf','.png','.jpg','.jpeg','.webp','.gif'):
        return send_file(p,as_attachment=False,download_name=r['name'])
    if ext=='.docx':
        try:
            from markupsafe import escape
            with zipfile.ZipFile(p) as z:
                xml=z.read('word/document.xml').decode('utf-8','ignore')
            import re
            xml=xml.replace('</w:p>','\\n').replace('</w:tr>','\\n')
            txt=re.sub(r'<[^>]+>','',xml)
            import html as _html
            txt=_html.unescape(txt)
            body='<br>'.join(str(escape(x)) for x in txt.splitlines() if x.strip())
            return Response(f'''<!doctype html><meta charset="utf-8"><style>body{{font-family:Segoe UI,Arial;background:#eef2f0;margin:0;padding:24px;color:#18251f}}.page{{background:white;max-width:900px;min-height:1000px;margin:auto;padding:55px 65px;box-shadow:0 3px 18px #0002;line-height:1.55}}.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style><div class="page">{body}</div>''',mimetype='text/html')
        except Exception:
            pass
    from markupsafe import escape
    n=escape(r['name'])
    return Response(f'''<!doctype html><meta charset="utf-8"><style>body{{font-family:Segoe UI,Arial;background:#f3f5f4;display:grid;place-items:center;height:90vh}}.b{{background:white;padding:28px;border-radius:14px}}.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style><div class="b"><h2>{n}</h2><p>Podgląd tego formatu nie jest dostępny. Użyj przycisku Pobierz.</p></div>''',mimetype='text/html')

@app.get('/file/<int:i>')
def file(i):
    if not session.get('user'): return jsonify(error='login'),401
    c=db(); r=c.execute('select * from docs where id=?',(i,)).fetchone(); c.close()
    p=_doc_path(r)
    if not r or not p: return jsonify(error='404'),404
    return send_file(p, as_attachment=request.args.get('download')=='1', download_name=r['name'])

@app.route('/api/admin/access', methods=['GET','POST'])
def admin_access():
    if not api_ok(): return jsonify(error='bad key'),403
    c=db()
    if request.method=='GET':
        r=c.execute("select id,login from users where role='admin' order by id limit 1").fetchone(); c.close()
        return jsonify(login=(r['login'] if r else ''))
    x=request.get_json(silent=True) or {}
    login_name=str(x.get('login','')).strip()
    password=str(x.get('password',''))
    if len(login_name)<3: c.close(); return jsonify(error='Login musi mieć co najmniej 3 znaki'),400
    if len(password)<6: c.close(); return jsonify(error='Hasło musi mieć co najmniej 6 znaków'),400
    r=c.execute("select id from users where role='admin' order by id limit 1").fetchone()
    if r:
        c.execute('update users set login=?,pass=? where id=?',(login_name,ph(password),r['id']))
        pass  # Pozostaw konta rzeczoznawcow przy zmianie hasla administratora
    else:
        c.execute('insert into users(login,pass,role) values(?,?,?)',(login_name,ph(password),'admin'))
    c.commit(); c.close()
    return jsonify(ok=True,login=login_name)

@app.get('/api/admin/vehicles')
def admin_vehicles():
    if not api_ok(): return jsonify(error='bad key'),403
    c=db(); out=[]
    for r in c.execute('select * from vehicles order by updated desc'):
        x=vdict(r); kinds={d['kind'] for d in c.execute('select kind from docs where vehicle_id=?',(r['id'],)).fetchall()}; x.update(has_opis='opis' in kinds,has_wycena='wycena' in kinds,has_raport='raport' in kinds,has_soh='soh' in kinds,has_wycena_ai='wycena_ai' in kinds,has_opis_2life='opis_2life' in kinds); out.append(x)
    c.close(); return jsonify(vehicles=out)

@app.post('/api/vehicles/<path:pid>/quick-valuation')
def quick_valuation(pid):
    if 'user' not in session: return jsonify(error='auth'),401
    # Production Supabase replaces this route with the server AI implementation.
    return jsonify(error='Automatyczna wycena AI wymaga aktywnego backendu AWM AI'),503

@app.post('/api/admin/vehicles/<path:pid>/ai-valuation')
def save_ai_valuation(pid):
    if not api_ok(): return jsonify(error='bad key'),403
    x=request.get_json(silent=True) or {}
    try:
        base=float(x.get('base_value',0) or 0)
        pct=float(x.get('correction_pct',0) or 0)
    except Exception:
        return jsonify(error='bad valuation'),400
    final=round(base*(1.0-pct/100.0),2)
    payload={
        'base_value':base,'correction_pct':pct,'final_value':final,
        'reason':str(x.get('reason','') or ''),
        'currency':'PLN','price_type':'NETTO',
        'updated_at':datetime.now().isoformat(timespec='seconds')
    }
    con=db()
    r=con.execute('select id from vehicles where portal_id=? or vin=?',(pid,pid)).fetchone()
    if not r:
        con.close(); return jsonify(error='vehicle not found'),404
    vid=r['id']; folder=FILES/str(vid); folder.mkdir(parents=True,exist_ok=True)
    dst=folder/'wycena_ai.json'
    dst.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    con.execute("delete from docs where vehicle_id=? and kind='wycena_ai'",(vid,))
    con.execute("insert into docs(vehicle_id,kind,name,path) values(?,?,?,?,?)" if False else "insert into docs(vehicle_id,kind,name,path) values(?,?,?,?)",
                (vid,'wycena_ai','Wycena_AI_AWM.json',str(dst)))
    con.execute("update vehicles set show_wycena_ai=1,updated=? where id=?",(datetime.now().isoformat(timespec='seconds'),vid))

    acols={r[1] for r in c.execute('pragma table_info(announcements)').fetchall()}
    if 'important' not in acols: c.execute('alter table announcements add column important INTEGER DEFAULT 0')
    con.commit(); con.close()
    return jsonify(ok=True,**payload)

@app.post('/api/admin/vehicles/<path:pid>/visibility')
def visibility(pid):
    if not api_ok(): return jsonify(error='bad key'),403
    x=request.get_json(silent=True) or {}; c=db(); r=c.execute('select id from vehicles where portal_id=?',(pid,)).fetchone()
    if not r: c.close(); return jsonify(error='vehicle not found'),404
    vals=[1 if x.get(k,False) else 0 for k in ('opis','wycena','raport','soh','wycena_ai')]
    c.execute('update vehicles set show_opis=?,show_wycena=?,show_raport=?,show_soh=?,show_wycena_ai=? where id=?',(*vals,r['id'])); c.commit(); c.close(); return jsonify(ok=True)

@app.post('/api/admin/vehicles/<path:pid>/document/<kind>')
def add_document(pid,kind):
    if not api_ok(): return jsonify(error='bad key'),403
    if kind not in ('opis','opis_pdf','wycena','raport','soh','wycena_ai','opis_2life'): return jsonify(error='bad kind'),400
    c=db(); r=c.execute('select id from vehicles where portal_id=?',(pid,)).fetchone()
    if not r: c.close(); return jsonify(error='vehicle not found'),404
    vid=r['id']; name=safe(request.args.get('name') or ('dokument_'+kind))
    data=request.get_data()
    if not data or len(data)<32: c.close(); return jsonify(error='empty document'),400
    d=FILES/str(vid); d.mkdir(parents=True,exist_ok=True)
    dst=d/(secrets.token_hex(4)+'_'+name); dst.write_bytes(data)
    preview=None
    if kind=='opis' and dst.suffix.lower()=='.docx':
        td=Path(tempfile.mkdtemp(dir=str(d)))
        try:
            office=shutil.which('libreoffice') or shutil.which('soffice') or '/usr/bin/libreoffice'
            profile=td/'profile'; profile.mkdir()
            env=os.environ.copy(); env['HOME']=str(td)
            rr=subprocess.run([office,'-env:UserInstallation=file://'+str(profile),'--headless','--convert-to','pdf','--outdir',str(td),str(dst)],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,env=env)
            made=td/(dst.stem+'.pdf')
            if rr.returncode!=0 or not made.is_file() or made.stat().st_size<1000:
                msg=(rr.stderr or rr.stdout or b'').decode(errors='ignore')[-600:]
                dst.unlink(missing_ok=True); c.close(); return jsonify(error='server pdf conversion failed',detail=msg),500
            preview=d/(secrets.token_hex(4)+'_'+Path(name).stem+'.pdf'); shutil.copy2(made,preview)
        except Exception as ex:
            dst.unlink(missing_ok=True); c.close(); return jsonify(error='server pdf conversion unavailable',detail=str(ex)),500
        finally: shutil.rmtree(td,ignore_errors=True)
    for old in c.execute('select id,path from docs where vehicle_id=? and kind=?',(vid,kind)).fetchall():
        try: Path(old['path']).unlink(missing_ok=True)
        except: pass
    c.execute('delete from docs where vehicle_id=? and kind=?',(vid,kind))
    c.execute('insert into docs(vehicle_id,kind,name,path) values(?,?,?,?)',(vid,kind,name,str(dst)))
    preview_id=None
    if preview is not None:
        for old in c.execute("select id,path from docs where vehicle_id=? and kind='opis_pdf'",(vid,)).fetchall():
            try: Path(old['path']).unlink(missing_ok=True)
            except: pass
        c.execute("delete from docs where vehicle_id=? and kind='opis_pdf'",(vid,))
        cur=c.execute('insert into docs(vehicle_id,kind,name,path) values(?,?,?,?)',(vid,'opis_pdf',preview.name,str(preview)))
        preview_id=cur.lastrowid
    c.execute('update vehicles set '+{'opis':'show_opis','opis_pdf':'show_opis','wycena':'show_wycena','raport':'show_raport','soh':'show_soh','wycena_ai':'show_wycena_ai'}[kind]+'=1 where id=?',(vid,))
    c.commit(); c.close()
    return jsonify(ok=True,size=len(data),preview_generated=bool(preview),preview_id=preview_id)

@app.delete('/api/admin/vehicles/<path:pid>')
def expire(pid):
    # DELETE oznacza faktyczne usuniecie kopii z Portalu. AWM Cloud pozostaje nietkniety.
    if not api_ok(): return jsonify(error='bad key'),403
    c=db(); r=c.execute('select id from vehicles where portal_id=?',(pid,)).fetchone()
    if not r:
        c.close(); return jsonify(ok=True,deleted=False)
    vid=r['id']
    paths=[x['path'] for x in c.execute('select path from docs where vehicle_id=?',(vid,)).fetchall()]
    c.execute('delete from docs where vehicle_id=?',(vid,))
    c.execute('delete from vehicles where id=?',(vid,))
    c.commit(); c.close()
    for pp in paths:
        try: Path(pp).unlink(missing_ok=True)
        except Exception: pass
    shutil.rmtree(FILES/str(vid),ignore_errors=True)
    return jsonify(ok=True,deleted=True)
def _zip_request_to_temp(prefix):
    td=Path(tempfile.mkdtemp(prefix=prefix))
    zp=td/'p.zip'
    # Keep the original, known-working request.get_data() transport.
    zp.write_bytes(request.get_data())
    with zipfile.ZipFile(zp) as z:
        z.extractall(td/'x')
    return td

@app.route('/api/publish-auto', methods=['GET','HEAD','OPTIONS','POST'])
def publish_auto():
    if request.method != 'POST':
        return jsonify(ok=True, publish=True, endpoint='/api/publish-auto')
    if not api_ok(): return jsonify(error='bad key'),403
    pid=(request.args.get('id') or '').strip()
    if not pid: return jsonify(error='missing id'),400
    td=None
    try:
        td=_zip_request_to_temp('awm_auto_')
        meta=json.loads((td/'x'/'vehicle.json').read_text(encoding='utf-8'))
        c=db(); r=c.execute('select id from vehicles where portal_id=?',(pid,)).fetchone()
        if r:
            vid=r['id']
            # AUTO refreshes only photos/thumbs; documents remain untouched.
            olds=c.execute("select id,path from docs where vehicle_id=? and kind in ('photo','thumb')",(vid,)).fetchall()
            for old in olds:
                try: Path(old['path']).unlink(missing_ok=True)
                except Exception: pass
            c.execute("delete from docs where vehicle_id=? and kind in ('photo','thumb')",(vid,))
            c.execute('update vehicles set marka=?,model=?,rej=COALESCE(NULLIF(?,''),rej),vin=?,przebieg=?,rok=?,updated=?,active=1 where id=?',
                      (meta.get('marka',''),meta.get('model',''),_awm_meta_registration(meta),meta.get('vin',''),
                       meta.get('przebieg',''),meta.get('rok',''),datetime.now().isoformat(timespec='minutes'),vid))
        else:
            cur=c.execute('insert into vehicles(portal_id,marka,model,rej,vin,przebieg,rok,updated,active) values(?,?,?,?,?,?,?,?,1)',
                          (pid,meta.get('marka',''),meta.get('model',''),_awm_meta_registration(meta),meta.get('vin',''),
                           meta.get('przebieg',''),meta.get('rok',''),datetime.now().isoformat(timespec='minutes')))
            vid=cur.lastrowid
        d=FILES/str(vid); d.mkdir(parents=True,exist_ok=True)
        counts={}
        for folder,kind in {'ZDJECIA':'photo','MINIATURY':'thumb'}.items():
            src=td/'x'/folder; n=0
            if src.is_dir():
                for f in src.iterdir():
                    if f.is_file():
                        dst=d/(secrets.token_hex(4)+'_'+safe(f.name)); shutil.copy2(f,dst)
                        c.execute('insert into docs(vehicle_id,kind,name,path) values(?,?,?,?)',(vid,kind,f.name,str(dst))); n+=1
            counts[kind]=n
        c.commit(); c.close()
        return jsonify(ok=True,id=pid,files=counts)
    except Exception as ex:
        return jsonify(error=str(ex)),400
    finally:
        if td: shutil.rmtree(td,ignore_errors=True)

@app.route('/api/publish-docs', methods=['GET','HEAD','OPTIONS','POST'])
def publish_docs():
    if request.method != 'POST':
        return jsonify(ok=True, publish=True, endpoint='/api/publish-docs')
    if not api_ok(): return jsonify(error='bad key'),403
    pid=(request.args.get('id') or '').strip()
    if not pid: return jsonify(error='missing id'),400
    td=None
    try:
        td=_zip_request_to_temp('awm_docs_')
        c=db(); r=c.execute('select id from vehicles where portal_id=?',(pid,)).fetchone()
        if not r: c.close(); return jsonify(error='vehicle not found - send AUTO first'),404
        vid=r['id']; d=FILES/str(vid); d.mkdir(parents=True,exist_ok=True)
        counts={}
        for folder,kind in {'OPIS':'opis','WYCENA':'wycena','DIAG':'raport'}.items():
            # Replace only this document type; AUTO/photos remain untouched.
            olds=c.execute('select id,path from docs where vehicle_id=? and kind=?',(vid,kind)).fetchall()
            for old in olds:
                try: Path(old['path']).unlink(missing_ok=True)
                except Exception: pass
            c.execute('delete from docs where vehicle_id=? and kind=?',(vid,kind))
            src=td/'x'/folder; files=[f for f in src.iterdir() if f.is_file()] if src.is_dir() else []
            if files: files=[max(files,key=lambda f:f.stat().st_mtime)]
            for f in files:
                dst=d/(secrets.token_hex(4)+'_'+safe(f.name)); shutil.copy2(f,dst)
                c.execute('insert into docs(vehicle_id,kind,name,path) values(?,?,?,?)',(vid,kind,f.name,str(dst)))
            counts[kind]=len(files)
        c.execute('update vehicles set updated=? where id=?',(datetime.now().isoformat(timespec='minutes'),vid))
        c.commit(); c.close()
        return jsonify(ok=True,id=pid,files=counts)
    except Exception as ex:
        return jsonify(error=str(ex)),400
    finally:
        if td: shutil.rmtree(td,ignore_errors=True)

@app.route('/api/publish', methods=['GET','HEAD','OPTIONS','POST'])
def publish():
    if request.method != 'POST':
        return jsonify(ok=True, publish=True, endpoint='/api/publish')
    if not api_ok(): return jsonify(error='bad key'),403
    pid=(request.args.get('id') or '').strip()
    if not pid: return jsonify(error='missing id'),400
    td=Path(tempfile.mkdtemp(prefix='awm53_'))
    try:
        zp=td/'p.zip'; zp.write_bytes(request.get_data())
        with zipfile.ZipFile(zp) as z: z.extractall(td/'x')
        meta=json.loads((td/'x'/'vehicle.json').read_text(encoding='utf-8'))
        c=db(); r=c.execute('select id from vehicles where portal_id=?',(pid,)).fetchone()
        if r:
            vid=r['id']
            for old in c.execute('select path from docs where vehicle_id=?',(vid,)).fetchall(): Path(old['path']).unlink(missing_ok=True)
            c.execute('delete from docs where vehicle_id=?',(vid,))
            c.execute('update vehicles set marka=?,model=?,rej=COALESCE(NULLIF(?,''),rej),vin=?,przebieg=?,rok=?,updated=?,active=1 where id=?',(meta.get('marka',''),meta.get('model',''),_awm_meta_registration(meta),meta.get('vin',''),meta.get('przebieg',''),meta.get('rok',''),datetime.now().isoformat(timespec='minutes'),vid))
        else:
            cur=c.execute('insert into vehicles(portal_id,marka,model,rej,vin,przebieg,rok,updated,active) values(?,?,?,?,?,?,?,?,1)',(pid,meta.get('marka',''),meta.get('model',''),_awm_meta_registration(meta),meta.get('vin',''),meta.get('przebieg',''),meta.get('rok',''),datetime.now().isoformat(timespec='minutes'))); vid=cur.lastrowid
        d=FILES/str(vid); shutil.rmtree(d,ignore_errors=True); d.mkdir(parents=True,exist_ok=True)
        for folder,kind in {'ZDJECIA':'photo','MINIATURY':'thumb','OPIS':'opis','WYCENA':'wycena','DIAG':'raport'}.items():
            src=td/'x'/folder
            if src.is_dir():
                files=[f for f in src.iterdir() if f.is_file()]
                if kind in ('opis','wycena','raport') and files:
                    files=[max(files,key=lambda f:f.stat().st_mtime)]
                for f in files:
                    dst=d/(secrets.token_hex(4)+'_'+safe(f.name)); shutil.copy2(f,dst); c.execute('insert into docs(vehicle_id,kind,name,path) values(?,?,?,?)',(vid,kind,f.name,str(dst)))
        c.commit()
        counts={k:c.execute('select count(*) n from docs where vehicle_id=? and kind=?',(vid,k)).fetchone()['n'] for k in ('photo','thumb','opis','wycena','raport')}
        c.close(); return jsonify(ok=True,id=pid,files=counts)
    except Exception as ex: return jsonify(error=str(ex)),400
    finally: shutil.rmtree(td,ignore_errors=True)

# Workshop R42 bridge — isolated from existing inspection routes.
if os.getenv('SUPABASE_URL') and os.getenv('SUPABASE_SECRET_KEY'):
    from workshop_bridge import install as install_workshop_bridge
    install_workshop_bridge(app)

# Persistent Supabase backend (enabled only when configured on the host)
if os.getenv('SUPABASE_URL') and os.getenv('SUPABASE_SECRET_KEY'):
    from supabase_backend import install_supabase
    install_supabase(app)


def _persistent_messages():
    if os.getenv('SUPABASE_URL') and os.getenv('SUPABASE_SECRET_KEY'):
        from supabase_backend import sb
        return sb
    return None

@app.post('/api/vehicles/<vehicle_id>/collected')
def confirm_vehicle_collected(vehicle_id):
    user=session.get('user')
    if not user: return jsonify(error='Wymagane logowanie'),401
    sb=_persistent_messages()
    if sb:
        from supabase_backend import _vehicle
        v=_vehicle(vehicle_id)
        if not v or not v.get('active',True): return jsonify(error='Pojazd nie jest dostępny'),404
        ref=str(v.get('portal_id') or v.get('id'))
    else:
        con=db(); row=con.execute('select id,marka,model,rej,vin from vehicles where (portal_id=? or cast(id as text)=?) and active=1',(vehicle_id,vehicle_id)).fetchone(); con.close()
        if not row: return jsonify(error='Pojazd nie jest dostępny'),404
        v=dict(row); ref=str(v['id'])
    msg='POJAZD POBRANY — {} {} | Rejestracja: {} | VIN: {}. Rzeczoznawca potwierdził pobranie dokumentacji. Pojazd można usunąć z publikacji.'.format(v.get('marka') or '',v.get('model') or '',v.get('rej') or v.get('rejestracja') or 'brak',v.get('vin') or 'brak')
    name=user.get('login','Rzeczoznawca') if isinstance(user,dict) else str(user)
    created=datetime.now().isoformat(timespec='minutes')
    if sb: sb.table('portal_questions').insert({'vehicle_id':ref,'user':name[:80],'text':msg,'created':created,'read':0}).execute()
    else:
        con=db(); con.execute('insert into questions(vehicle_id,user,text,created,read) values(?,?,?,?,0)',(int(ref),name[:80],msg,created)); con.commit(); con.close()
    return jsonify(ok=True)

@app.post('/api/questions')
def add_question():
    if 'user' not in session: return jsonify(error='auth'),401
    x=request.get_json(silent=True) or {}
    message=str(x.get('text','')).strip()
    if not message: return jsonify(error='Wpisz treść zapytania'),400
    if len(message)>2000: return jsonify(error='Zapytanie jest za długie'),400
    name=str(x.get('name','')).strip()[:80] or str(session.get('user',''))
    created=datetime.now().isoformat(timespec='minutes')
    sb=_persistent_messages()
    if sb: sb.table('portal_questions').insert({'vehicle_id':None,'user':name,'text':message,'created':created,'read':0}).execute()
    else:
        con=db(); con.execute('insert into questions(vehicle_id,user,text,created,read) values(?,?,?,?,0)',(None,name,message,created)); con.commit(); con.close()
    return jsonify(ok=True)

@app.get('/api/admin/questions')
def admin_questions():
    if not api_ok(): return jsonify(error='bad key'),403
    sb=_persistent_messages()
    if sb:
        out=sb.table('portal_questions').select('*').order('id',desc=True).limit(200).execute().data or []
        for item in out:
            item.update({'marka':None,'model':None,'rej':None,'vin':None})
    else:
        con=db(); out=[dict(r) for r in con.execute('select q.id,q.user,q.text,q.created,q.read,v.marka,v.model,v.rej,v.vin from questions q left join vehicles v on v.id=q.vehicle_id order by q.id desc limit 200')]; con.close()
    return jsonify(questions=out,unread=sum(1 for r in out if not int(r.get('read') or 0)))

@app.post('/api/admin/questions/read')
def admin_questions_read():
    if not api_ok(): return jsonify(error='bad key'),403
    sb=_persistent_messages()
    if sb: sb.table('portal_questions').update({'read':1}).eq('read',0).execute()
    else:
        con=db(); con.execute('update questions set read=1 where read=0'); con.commit(); con.close()
    return jsonify(ok=True,unread=0)

@app.post('/api/admin/questions/delete')
def admin_questions_delete():
    if not api_ok(): return jsonify(error='bad key'),403
    x=request.get_json(silent=True) or {}
    try: ids=[int(i) for i in (x.get('ids') or [])]
    except: return jsonify(error='bad ids'),400
    if not ids: return jsonify(ok=True,deleted=0)
    sb=_persistent_messages()
    if sb: deleted=len(sb.table('portal_questions').delete().in_('id',ids).select('id').execute().data or [])
    else:
        con=db(); marks=','.join('?' for _ in ids); cur=con.execute(f'delete from questions where id in ({marks})',ids); con.commit(); deleted=cur.rowcount; con.close()
    return jsonify(ok=True,deleted=deleted)

@app.post('/api/admin/announcements')
def admin_add_announcement():
    if not api_ok(): return jsonify(error='bad key'),403
    x=request.get_json(silent=True) or {}; message=str(x.get('text','')).strip()
    if not message: return jsonify(error='Brak treści'),400
    if len(message)>3000: return jsonify(error='Informacja jest za długa'),400
    created=datetime.now().isoformat(timespec='minutes'); important=1 if x.get('important') else 0
    sb=_persistent_messages()
    if sb: sb.table('portal_announcements').insert({'text':message,'created':created,'important':important}).execute()
    else:
        con=db(); con.execute('insert into announcements(text,created,important) values(?,?,?)',(message,created,important)); con.commit(); con.close()
    return jsonify(ok=True,created=created)

def _announcements(limit):
    sb=_persistent_messages()
    if sb: return sb.table('portal_announcements').select('*').order('id',desc=True).limit(limit).execute().data or []
    con=db(); out=[dict(r) for r in con.execute('select id,text,created,important from announcements order by id desc limit ?',(limit,))]; con.close(); return out

@app.get('/api/announcements/latest')
def latest_announcement():
    if 'user' not in session: return jsonify(error='auth'),401
    out=_announcements(20)
    return jsonify(announcements=out,text=(out[0]['text'] if out else ''),created=(out[0]['created'] if out else ''))

@app.get('/api/admin/announcements')
def admin_announcements():
    if not api_ok(): return jsonify(error='bad key'),403
    out=_announcements(200)
    return jsonify(announcements=out,count=len(out))

@app.post('/api/admin/announcements/delete')
def admin_announcements_delete():
    if not api_ok(): return jsonify(error='bad key'),403
    x=request.get_json(silent=True) or {}
    try: ids=[int(i) for i in (x.get('ids') or [])]
    except: return jsonify(error='bad ids'),400
    if not ids: return jsonify(ok=True,deleted=0)
    sb=_persistent_messages()
    if sb: deleted=len(sb.table('portal_announcements').delete().in_('id',ids).select('id').execute().data or [])
    else:
        con=db(); marks=','.join('?' for _ in ids); cur=con.execute(f'delete from announcements where id in ({marks})',ids); con.commit(); deleted=cur.rowcount; con.close()
    return jsonify(ok=True,deleted=deleted)

# --- AWM desktop updater / suggestions ---
# Desktop updates are published explicitly from the administrator panel.
# Keep files in Supabase Storage, not on Render's ephemeral filesystem.
AWM_UPDATE_BUCKET = 'awm-desktop-updates'

def _awm_update_storage():
    import supabase_backend as backend
    client = getattr(backend, 'sb', None)
    if client is None:
        raise RuntimeError('Supabase niedostępna')
    return client.storage.from_(AWM_UPDATE_BUCKET)

def _awm_update_manifest_data():
    try:
        payload = _awm_update_storage().download('manifest.json')
        result = json.loads(payload.decode('utf-8'))
        if not isinstance(result, dict) or not result.get('sha256'):
            raise ValueError('Nieprawidłowy manifest')
        return result
    except Exception:
        return None

@app.get('/api/awm-updater/manifest.json')
def awm_updater_manifest():
    manifest = _awm_update_manifest_data()
    if manifest is None:
        return jsonify({'version':'0.0.0','notes':'Brak opublikowanej aktualizacji'}), 200
    return jsonify({
        'version': manifest['version'],
        'download_url': request.url_root.rstrip('/') + '/api/awm-updater/package.zip',
        'sha256': manifest['sha256'],
        'notes': manifest.get('notes','')
    })

@app.get('/api/awm-updater/package.zip')
def awm_updater_package():
    manifest = _awm_update_manifest_data()
    if not manifest:
        return jsonify(error='Brak aktualizacji'),404
    try:
        payload = _awm_update_storage().download(manifest['path'])
        if hashlib.sha256(payload).hexdigest() != manifest['sha256']:
            return jsonify(error='Błędna suma kontrolna'),503
        return send_file(io.BytesIO(payload),mimetype='application/zip',
                         as_attachment=True,download_name='AWM_UPDATE_'+manifest['version']+'.zip')
    except Exception:
        return jsonify(error='Paczka niedostępna'),503

@app.route('/admin/aktualizacje', methods=['GET'])
def awm_updates_panel():
    if (session.get('user') or {}).get('role') != 'admin':
        return Response('Zaloguj się jako administrator AWM.',status=403)
    page = """<!doctype html><html lang="pl"><meta charset="utf-8"><title>AWM Aktualizacje</title>
    <style>body{font:16px Arial;background:#eef5f2;color:#153d30;max-width:680px;margin:45px auto;padding:20px}
    main{background:white;padding:26px;border-radius:14px}button{padding:12px 22px;background:#076e4b;color:white;border:0;border-radius:7px;cursor:pointer}
    input,textarea{margin:8px 0 20px;padding:10px;width:95%}small{color:#555}.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style>
    <main><h2>AWM — AKTUALIZACJE PROGRAMU</h2>
    <p>Publikacja poprawki dla PRZEGLĄD AWM. Tylko pliki kodu; archiwa nie są modyfikowane.</p>
    <form id="f"><label>Numer wersji</label><input name="version" value="5.3.148" required pattern="[0-9]+\\.[0-9]+\\.[0-9]+">
    <label>Paczka aktualizacji ZIP</label><input name="package" type="file" accept=".zip" required>
    <label>Opis zmian</label><textarea name="notes" rows="3">Materiały 5W30 i raport miesięczny</textarea>
    <button type="submit">PUBLIKUJ AKTUALIZACJĘ</button></form>
    <p id="msg"></p><p><a href="/">Powrót do portalu</a></p></main>
    <script>document.getElementById('f').onsubmit=async(e)=>{
      e.preventDefault();const m=document.getElementById('msg');m.textContent='Wysyłanie i weryfikacja...';
      try{const r=await fetch('/api/admin/awm-updater/publish',{method:'POST',body:new FormData(e.target)});
      const d=await r.json();m.textContent=d.ok?'Opublikowano '+d.version+' — SHA-256: '+d.sha256:(d.error||'Błąd publikacji');}
      catch(ex){m.textContent='Błąd połączenia: '+ex.message;}};</script></html>"""
    return Response(page,mimetype='text/html')

@app.post('/api/admin/awm-updater/publish')
def awm_updates_publish():
    if (session.get('user') or {}).get('role') != 'admin':
        return jsonify(error='Brak uprawnień'),403
    import re
    version=str(request.form.get('version','')).strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',version):
        return jsonify(error='Nieprawidłowa wersja'),400
    f=request.files.get('package')
    if not f: return jsonify(error='Brak ZIP'),400
    payload=f.read(5*1024*1024+1)
    if len(payload)>5*1024*1024: return jsonify(error='Paczka za duża'),413
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            names=z.namelist()
            allowed={'generator_awm.py','awm_safe_updater.py'}
            if set(names)!=allowed or len(names)!=2 or z.testzip() is not None:
                return jsonify(error='ZIP musi zawierać dokładnie generator_awm.py i awm_safe_updater.py'),400
            for name in allowed:
                code=z.read(name)
                if len(code)>4*1024*1024: return jsonify(error='Plik za duży'),400
                compile(code,name,'exec')
            main=z.read('generator_awm.py').decode('utf-8')
            if not re.search(r"APP_VERSION\s*=\s*"+re.escape(repr(version)),main):
                return jsonify(error='Numer wersji w kodzie nie zgadza się z formularzem'),400
    except Exception as ex:
        return jsonify(error='Błędny ZIP: '+str(ex)[:150]),400
    digest=hashlib.sha256(payload).hexdigest()
    path='packages/'+version.replace('.','_')+'_'+digest[:16]+'.zip'
    manifest={'version':version,'sha256':digest,'path':path,
              'notes':str(request.form.get('notes',''))[:500]}
    try:
        import supabase_backend as backend
        sb=getattr(backend,'sb',None)
        if sb is None: raise RuntimeError('Supabase niedostępna')
        try: sb.storage.create_bucket(AWM_UPDATE_BUCKET,options={'public':False})
        except Exception: pass
        storage=sb.storage.from_(AWM_UPDATE_BUCKET)
        storage.upload(path,payload,{'content-type':'application/zip'})
        check=storage.download(path)
        if hashlib.sha256(check).hexdigest()!=digest:
            raise RuntimeError('Niepowodzenie kontroli SHA-256 na serwerze')
        # Manifest is published LAST, after the full ZIP has been verified.
        manifest_bytes=json.dumps(manifest,ensure_ascii=False).encode('utf-8')
        storage.upload('manifest.json',manifest_bytes,
                       {'content-type':'application/json','upsert':'true'})
        return jsonify(ok=True,version=version,sha256=digest)
    except Exception as ex:
        return jsonify(error='Publikacja nieudana: '+str(ex)[:180]),503

def _awm_suggestions_sb():
    try:
        import supabase_backend as _sbm
        return getattr(_sbm,'sb',None)
    except Exception:
        return None

@app.post('/api/awm-updater/suggestions')
def awm_updater_suggestions_post():
    d=request.get_json(silent=True) or {}
    txt=str(d.get('text') or '').strip()
    if not txt: return jsonify({'ok':False,'error':'empty'}),400
    row={'text':txt[:10000],'version':str(d.get('version') or '')[:50],'computer':str(d.get('computer') or '')[:120],'client_id':str(d.get('client_id') or '')[:100],'sent_at':str(d.get('sent_at') or datetime.now().isoformat(timespec='seconds'))[:80],'received_at':datetime.now().isoformat(timespec='seconds'),'status':'NOWA'}
    sb=_awm_suggestions_sb()
    if not sb:
        return jsonify({'ok':False,'error':'Baza Supabase niedostępna. Sugestia nie została zapisana; spróbuj ponownie.'}),503
    try:
        result=sb.table('awm_suggestions').insert(row).execute()
        if not (getattr(result,'data',None) or []):
            return jsonify({'ok':False,'error':'Brak potwierdzenia zapisu sugestii w Supabase.'}),503
        return jsonify({'ok':True,'storage':'supabase'})
    except Exception:
        return jsonify({'ok':False,'error':'Błąd zapisu w Supabase. Sugestia nie została zapisana; spróbuj ponownie.'}),503

@app.get('/api/awm-updater/suggestions/mine')
def awm_updater_suggestions_mine():
    client_id=str(request.args.get('client_id') or '').strip()[:100]
    if not client_id:
        return jsonify({'ok':False,'error':'client_id'}),400
    sb=_awm_suggestions_sb()
    if not sb:
        return jsonify({'ok':False,'error':'storage'}),503
    try:
        rr=sb.table('awm_suggestions').select('id,text,version,sent_at,received_at,status').eq('client_id',client_id).order('id',desc=True).limit(100).execute()
        return jsonify({'ok':True,'suggestions':getattr(rr,'data',None) or []})
    except Exception as ex:
        return jsonify({'ok':False,'error':str(ex)[:200]}),500

@app.get('/api/awm-updater/suggestions')
def awm_updater_suggestions_get():
    key=request.args.get('key','')
    if not hmac.compare_digest(key,API_KEY): return jsonify({'ok':False}),403
    sb=_awm_suggestions_sb()
    if sb:
        try:
            rr=sb.table('awm_suggestions').select('id,text,version,computer,sent_at,received_at,status').order('id',desc=True).limit(200).execute()
            rows=getattr(rr,'data',None) or []
            return jsonify({'ok':True,'storage':'supabase','suggestions':rows})
        except Exception:
            pass
    p=DATA/'awm_suggestions.jsonl'; rows=[]
    if p.exists():
        for line in p.read_text(encoding='utf-8',errors='ignore').splitlines()[-200:]:
            try: rows.append(json.loads(line))
            except: pass
    return jsonify({'ok':True,'storage':'local-fallback','suggestions':rows})


# AWM WARSZTAT online: formularz zgłoszeń wykorzystuje istniejący,
# trwały kanał pytań (Supabase, jeżeli skonfigurowany).
WORKSHOP_PAGE = r'''<!doctype html><html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AWM WARSZTAT — w budowie</title>
<style>*{box-sizing:border-box}body{margin:0;background:#eef5f2;color:#16352b;font:15px "Segoe UI",Arial,sans-serif}header{background:#004a35;color:white;padding:17px max(18px,5vw);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}a{color:inherit}header a{color:white;text-decoration:none}.topbuttons{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.topbuttons a{padding:9px 12px;border:1px solid #65ba9b;border-radius:6px}.wrap{max-width:930px;margin:38px auto;padding:0 16px}.hero{padding:34px 28px;background:white;border-radius:12px;box-shadow:0 4px 20px #004b2d15;text-align:center}.hero h1{font-size:28px;margin:0 0 12px}.hero p{color:#4c655a}.btn{background:#007c56;border:0;border-radius:6px;color:white;padding:12px 18px;font-weight:700;cursor:pointer}.btn:hover{background:#005c42}.panel{background:white;margin-top:20px;padding:22px;border-radius:10px;box-shadow:0 4px 20px #004b2d10}.hidden{display:none}.fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}label{display:block;font-weight:600;font-size:13px;margin-bottom:5px}input,textarea{width:100%;border:1px solid #a9bdb4;border-radius:5px;padding:10px;font:inherit}textarea{min-height:145px;resize:vertical}.wide{grid-column:1/-1}.notice{padding:12px;background:#e4f5ed;border-radius:5px;margin-top:12px}.error{color:#ad2929}.listitem{border-bottom:1px solid #dce6e0;padding:13px 0;white-space:pre-wrap;overflow-wrap:anywhere} .voice-launch{background:#076e4d;color:#fff;border:1px solid #39ae80;border-radius:7px;padding:9px 12px;font:700 12px 'Segoe UI',Arial,sans-serif;cursor:pointer;white-space:nowrap}.voice-launch:hover{background:#0b8058}.voice-overlay{position:fixed;inset:0;z-index:1000;background:#092b20a8;display:flex;align-items:center;justify-content:center;padding:16px}.voice-overlay.hidden{display:none}.voice-dialog{position:relative;width:min(100%,680px);max-height:calc(100dvh - 32px);overflow-y:auto;margin:0!important;box-shadow:0 15px 65px #00190e80!important}.voice-close{position:absolute;right:12px;top:10px;background:#edf6f0;border:0;border-radius:7px;padding:6px 10px;font-size:20px;cursor:pointer;color:#164a38}.voice-dialog h2{padding:0 30px}@media(max-width:600px){.fields{grid-template-columns:1fr}.hero{padding:22px 14px}.voice-launch{padding:8px;font-size:11px}.voice-dialog{padding:18px 12px}.voice-dialog h2{font-size:19px}}.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style></head><body>
<header class="awm-workshop-header"><div class="awm-workshop-brand"><div><strong>AWM <span>WARSZTAT</span></strong><small>DIAGNOSTYKA · NAPRAWA · SERWIS</small></div></div><div class="topbuttons"><button class="voice-launch" type="button" id="voiceOpen" aria-haspopup="dialog" aria-controls="voiceModal">🎙 REJESTRATOR GŁOSOWY</button><a href="/">← WRÓĆ DO PORTALU</a></div></header>
<main class="wrap">
<style>
.awm-preview{font-family:'Segoe UI',Arial,sans-serif;text-align:left;color:#173629;margin:0 auto 22px;max-width:1250px}
.awm-preview *{box-sizing:border-box}.awm-preview .preview-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:12px 0 16px}
.awm-preview h1{font-size:27px;margin:0 0 4px;color:#123c2b}.awm-preview .muted{color:#637a70;font-size:13px}.awm-preview .tag{font-size:11px;color:#865200;background:#fff1cb;border:1px solid #ecd28a;padding:7px 11px;border-radius:50px;font-weight:800}
.awm-preview .vehicle-card{background:#fff;border:1px solid #d9e7df;box-shadow:0 7px 24px #003d2512;border-radius:17px;overflow:hidden;display:grid;grid-template-columns:260px minmax(0,1fr) 185px}
.awm-preview .car-photo{min-height:175px;background:linear-gradient(145deg,#274b43,#101f2a);display:flex;flex-direction:column;align-items:center;justify-content:center;color:#fff;gap:7px}
.awm-preview .car-photo span{font-size:70px}.awm-preview .car-photo small{font-size:11px;color:#d7e9e1}
.awm-preview .vehicle-info{padding:20px}.awm-preview .vehicle-info h2{margin:0 0 6px;font-size:22px}.awm-preview .vehicle-info p{margin:6px 0;font-size:13px;color:#5b7168}
.awm-preview .side{border-left:1px solid #e0eae3;background:#f4faf6;padding:18px;display:flex;flex-direction:column;justify-content:center;gap:10px}
.awm-preview .side strong{font-size:12px}.awm-preview .side button{background:#007b4f;border:0;border-radius:8px;padding:11px;color:white;font-weight:700;cursor:pointer}
.awm-preview .side button:focus-visible,.awm-preview summary:focus-visible{outline:3px solid #e7a640}
.awm-preview .timeline{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin:15px 0}
.awm-preview .step{background:#fff;border:1px solid #dce6e0;border-radius:11px;padding:13px 8px;text-align:center;font-size:12px;font-weight:700;color:#567065}
.awm-preview .step b{display:block;font-size:21px;margin-bottom:5px}.awm-preview .step.on{background:#e2f6eb;border-color:#29ac71;color:#07683e}
.awm-preview .section-head{display:flex;justify-content:space-between;align-items:center;gap:10px;margin:20px 0 9px}.awm-preview .section-head h2{font-size:19px;margin:0}
.awm-preview .accordions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.awm-preview details{border:1px solid #dce7e1;border-radius:11px;background:#fff;overflow:hidden}
.awm-preview summary{list-style:none;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:15px;cursor:pointer;font-size:14px;font-weight:750}
.awm-preview summary::-webkit-details-marker{display:none}.awm-preview summary:after{content:'⌄';font-size:20px;color:#00885b}.awm-preview details[open] summary:after{content:'⌃'}
.awm-preview .inner{border-top:1px solid #e5eee8;padding:15px;color:#455e51;font-size:13px;line-height:1.55}
.awm-preview .inner em{color:#826c29;font-style:normal}.awm-preview .cost-row{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #ecf1ed}
.awm-preview .demo-note{font-size:12px;color:#647a6e;margin:12px 0 0}
@media(max-width:850px){.awm-preview .vehicle-card{grid-template-columns:210px 1fr}.awm-preview .side{grid-column:1/-1;border-left:0;border-top:1px solid #e0eae3;flex-direction:row;justify-content:space-between;align-items:center}.awm-preview .timeline{grid-template-columns:repeat(3,1fr)}}
@media(max-width:570px){.awm-preview .vehicle-card{grid-template-columns:1fr}.awm-preview .car-photo{min-height:145px}.awm-preview .accordions{grid-template-columns:1fr}.awm-preview .timeline{grid-template-columns:repeat(2,1fr)}.awm-preview .side{flex-wrap:wrap}}
.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style>
<style>.awm-preview .vehicle-card{display:grid;grid-template-columns:150px minmax(0,1fr) 130px;min-height:114px;align-items:stretch}
.awm-preview .car-photo{min-height:114px;border-radius:0;gap:2px}.awm-preview .car-photo span{font-size:43px}.awm-preview .car-photo strong{font-size:12px}.awm-preview .car-photo small{font-size:9px;text-align:center}
.awm-preview .vehicle-info{padding:11px 18px;display:flex;flex-direction:column;justify-content:center}.awm-preview .vehicle-info h2{font-size:17px;margin-bottom:2px}.awm-preview .vehicle-info p{font-size:12px;margin:3px 0}.awm-preview .side{padding:12px;gap:7px;align-items:stretch}.awm-preview .side strong{font-size:16px;text-align:center}.awm-preview .side button{font-size:12px}
.awm-preview #repairDetailArea[hidden]{display:none!important}
@media(max-width:650px){.awm-preview .vehicle-card{grid-template-columns:105px minmax(0,1fr)}.awm-preview .side{grid-column:1/-1;display:flex;flex-direction:row;justify-content:flex-end}.awm-preview .vehicle-info{padding:10px}.awm-preview .vehicle-info h2{font-size:15px}}
.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style>
<style>.awm-preview .vehicle-card{grid-template-columns:116px minmax(0,1fr) 135px;min-height:84px;border-radius:9px}.awm-preview .car-photo{min-height:84px}.awm-preview .car-photo span{font-size:34px}.awm-preview .vehicle-info{padding:9px 14px}.awm-preview .vehicle-info h2{font-size:14px;margin:0 0 6px}.awm-preview .awm-fields{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}.awm-preview .awm-fields>div{min-width:0}.awm-preview .awm-fields small{display:block;font-size:10px;color:#84968a}.awm-preview .awm-fields strong{display:block;font-size:11px;overflow-wrap:anywhere}.awm-preview .awm-status{padding:4px 7px;border-radius:5px;display:inline-block!important}.awm-preview .side{padding:10px;justify-content:center}.awm-preview .awm-demo-button{background:#e6eee9;color:#53695d;border-radius:7px;padding:10px 5px;text-align:center;font-size:12px;font-weight:700}@media(max-width:680px){.awm-preview .vehicle-card{grid-template-columns:95px minmax(0,1fr)}.awm-preview .awm-fields{grid-template-columns:repeat(2,minmax(0,1fr))}.awm-preview .side{grid-column:1/-1}}.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style><style>
/* Warsztat — zgodność wizualna z listą pojazdów Przegląd AWM */
body{background:#f1f7f4}
body>.wrap, .wrap{max-width:1500px;margin:30px auto;padding:0 22px}
.awm-preview{max-width:none!important}
.awm-preview .preview-head{margin:0 0 22px}
.awm-preview .vehicle-card{display:grid!important;grid-template-columns:108px minmax(0,1fr) 220px!important;gap:9px;align-items:center;min-height:81px!important;background:#fff;border:1px solid #dce8e2!important;border-radius:10px!important;padding:6px!important;margin-bottom:8px!important;box-shadow:0 2px 5px #113e2510!important}
.awm-preview .car-photo{width:100px;height:68px;min-height:68px!important;background:#e6eeea!important;border-radius:7px!important;display:flex;align-items:center;justify-content:center;color:#71877c!important}
.awm-preview .car-photo span{font-size:29px!important}.awm-preview .car-photo small{font-size:9px!important;color:#60796d!important}
.awm-preview .vehicle-info{padding:2px 5px!important}
.awm-preview .vehicle-info h2{font-size:13px!important;margin:0 0 6px!important;line-height:1.1}
.awm-preview .awm-fields{display:grid!important;grid-template-columns:repeat(4,minmax(0,1fr))!important;gap:15px!important}
.awm-preview .awm-fields small{font-size:10px!important;color:#6d7d76!important}
.awm-preview .awm-fields strong{font-size:11px!important}
.awm-preview .awm-status{font-size:10px!important;padding:4px 6px!important;border-radius:6px!important}
.awm-preview .side{border:none!important;background:transparent!important;display:flex;flex-direction:row;align-items:center;justify-content:flex-end;gap:8px!important;padding:0 8px!important}
.awm-preview .side strong{font-size:12px!important;background:#e0e9e5;color:#24493a;padding:10px 18px;border-radius:6px;min-width:72px}
.awm-preview .side button,.awm-preview .awm-demo-button{font-size:11px!important;color:#fff!important;background:#8aa7bb!important;border:1px solid #607f8f!important;border-radius:6px!important;padding:9px 13px!important;min-width:95px;text-align:center;font-weight:800}
.awm-preview .side button{cursor:pointer}
.awm-preview .preview-head .tag{font-size:10px}
.awm-workshop-search{display:flex;gap:12px;margin:0 0 16px}
.awm-workshop-search input{height:45px;background:#fff;border:1px solid #d5e5dd;border-radius:9px;padding:12px 15px;font-size:14px}
.awm-workshop-search button{min-width:120px;border:0;border-radius:9px;background:#079954;color:white;font-weight:800;cursor:pointer}
@media(max-width:880px){.awm-preview .vehicle-card{grid-template-columns:90px minmax(0,1fr)!important}.awm-preview .car-photo{width:84px}.awm-preview .awm-fields{grid-template-columns:repeat(2,minmax(0,1fr))!important}.awm-preview .side{grid-column:1/-1!important;justify-content:flex-end!important}}
@media(max-width:490px){.wrap{padding:0 10px!important}.awm-preview .vehicle-info h2{font-size:12px!important}.awm-workshop-search button{min-width:75px}}
.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style><style>
/* Warsztat — proporcje oraz grafika inspirowane oryginalną listą Przegląd AWM. */
body{background:linear-gradient(180deg,#f4faf7,#edf6f2)!important}
header.awm-workshop-header{min-height:136px!important;background:linear-gradient(100deg,#003e2f 0%,#00533b 58%,#003c30 100%)!important;padding:18px max(22px,3.4vw)!important;position:relative;overflow:hidden;gap:22px}
header.awm-workshop-header::before{content:"";position:absolute;inset:0 23% 0 31%;background-image:linear-gradient(90deg,#004633 0%,transparent 22%,transparent 78%,#005039 100%),url("data:image/jpeg;base64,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");background-size:cover;background-position:center 43%;opacity:.92;pointer-events:none}
header.awm-workshop-header .awm-workshop-brand,header.awm-workshop-header .topbuttons{position:relative;z-index:1}
.awm-workshop-brand{display:flex;align-items:center;gap:32px;min-width:0}
.awm-workshop-brand>div>strong{display:block;font-size:clamp(25px,2vw,36px);letter-spacing:-.8px;font-weight:900;color:#fff}
.awm-workshop-brand>div>strong span{color:#36ce85}
.awm-workshop-brand small{font-size:12px;display:block;color:#e1f5e9;margin-top:4px}
.awm-workshop-mark{width:clamp(150px,23vw,315px);height:115px;opacity:.95}
header.awm-workshop-header .topbuttons{position:relative;z-index:1}
body>.wrap,.wrap{width:100%!important;max-width:1550px!important;margin:22px auto!important;padding:0 20px!important}
.awm-preview{max-width:none!important;width:100%!important}
.awm-preview .preview-head{margin:0 0 18px!important}
.awm-preview .preview-head h1{font-size:23px!important}
.awm-preview .vehicle-card{display:grid!important;grid-template-columns:112px minmax(0,1fr) 122px!important;align-items:center!important;width:100%!important;max-width:none!important;min-height:80px!important;padding:5px 9px 5px 5px!important;gap:11px!important;background:#fff!important;border:1px solid #dce9e3!important;border-radius:9px!important;margin-bottom:7px!important;box-shadow:0 2px 8px #103f2920!important}
.awm-preview .car-photo{width:105px!important;height:69px!important;min-height:69px!important;background:linear-gradient(140deg,#e0eae6,#f1f6f2)!important;border-radius:6px!important;color:#486558!important}
.awm-preview .car-photo span{font-size:26px!important}
.awm-preview .car-photo small{font-size:9px!important}
.awm-preview .vehicle-info{padding:3px 4px!important;min-width:0!important}
.awm-preview .vehicle-info h2{font-size:13px!important;margin-bottom:8px!important;color:#19352a!important}
.awm-preview .awm-fields{display:grid!important;grid-template-columns:repeat(4,minmax(0,1fr))!important;gap:clamp(8px,2vw,32px)!important;max-width:850px}
.awm-preview .awm-fields small{font-size:9px!important;line-height:1.2!important;color:#7d9187!important}
.awm-preview .awm-fields strong{font-size:11px!important}
.awm-preview .side{padding:0 4px!important;background:transparent!important;border:0!important;display:flex!important;justify-content:flex-end!important}
.awm-preview .side .awm-open-repair{border-radius:6px!important;padding:9px 12px!important;font-size:11px!important;min-width:90px!important;background:#84a9bd!important;color:#fff!important;border:1px solid #607f91!important;box-shadow:0 2px 2px #243b3030!important}
.awm-workshop-search{margin:10px 0 18px!important;gap:10px!important}
.awm-workshop-search input{flex:1!important;height:53px!important}
.awm-workshop-search button{height:53px!important;min-width:135px!important}
@media(max-width:800px){header.awm-workshop-header{min-height:110px!important}.awm-workshop-mark{width:140px;height:75px}.awm-preview .vehicle-card{grid-template-columns:90px minmax(0,1fr) 95px!important}.awm-preview .car-photo{width:84px!important}.awm-preview .awm-fields{grid-template-columns:repeat(2,minmax(0,1fr))!important}.awm-preview .side .awm-open-repair{min-width:78px!important}}
@media(max-width:560px){header.awm-workshop-header{padding:16px!important}.awm-workshop-mark{display:none}body>.wrap,.wrap{padding:0 10px!important}.awm-preview .vehicle-card{grid-template-columns:76px minmax(0,1fr)!important}.awm-preview .car-photo{width:72px!important}.awm-preview .side{grid-column:1/-1!important}.awm-preview .awm-fields{gap:6px!important}}
#awmLiveList{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;align-items:start}
#awmLiveList .vehicle-card{grid-template-columns:86px minmax(0,1fr) 85px!important;gap:7px!important;margin:0!important;min-width:0}
#awmLiveList .car-photo{width:82px!important;height:69px!important}
#awmLiveList .vehicle-info h2{margin:0 0 5px!important}
#awmLiveList .awm-fields{display:grid!important;grid-template-columns:minmax(0,1fr) minmax(0,1fr)!important;gap:8px!important}
#awmLiveList .awm-fields strong{overflow-wrap:anywhere}
#awmLiveList .side .awm-open-repair{min-width:65px!important;padding:8px!important}
@media(max-width:760px){#awmLiveList{grid-template-columns:1fr}}
.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style><section class="awm-preview" id="repairPreview" aria-label="Podgląd karty naprawy">
<div class="preview-head"><div><h1>🚘 Pojazdy w warsztacie</h1><div class="muted">Lista pojazdów — układ jak w portalu Przegląd AWM</div></div><span class="tag">ŁADOWANIE ZLECEŃ…</span></div>
<div class="awm-workshop-search"><input id="workshopSearch" type="search" placeholder="Szukaj: marka, model, rejestracja..." aria-label="Szukaj pojazdów"><button type="button" onclick="const q=document.getElementById('workshopSearch').value.toLocaleLowerCase('pl').trim();document.querySelectorAll('#repairPreview article.vehicle-card').forEach(c=>c.hidden=!c.textContent.toLocaleLowerCase('pl').includes(q))">⌕ Szukaj</button></div>





<div id="awmDemoPinGate" hidden role="dialog" aria-modal="true" aria-labelledby="awmPinGateTitle" style="position:fixed;inset:0;z-index:1100;background:#00180d99;display:flex;align-items:center;justify-content:center;padding:16px"><form id="awmDemoPinForm" style="width:100%;max-width:350px;border-radius:16px;background:#fff;padding:26px;box-shadow:0 16px 55px #102d2440"><h2 id="awmPinGateTitle" style="margin:0 0 10px">PIN pojazdu</h2><p style="margin:0 0 14px">Wpisz kod, aby zobaczyć kartę naprawy.</p><input id="awmDemoPinInput" type="password" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="off" placeholder="4 cyfry" aria-label="Czterocyfrowy PIN" required style="width:100%;font-size:25px;letter-spacing:9px;text-align:center;padding:12px;border:1px solid #a2c7b3;border-radius:9px;box-sizing:border-box"><p id="awmDemoPinError" role="alert" style="min-height:22px;color:#ae2929;margin:8px 0"></p><div style="display:flex;gap:10px"><button type="button" id="awmDemoPinCancel" style="flex:1;padding:11px;border:1px solid #c1d2c9;border-radius:8px;background:#fff">Anuluj</button><button type="submit" style="flex:1;padding:11px;border:0;border-radius:8px;background:#087c44;color:#fff;font-weight:800">Otwórz kartę</button></div><p style="font-size:11px;color:#65786a">Podgląd demonstracyjny jest zablokowany. Prawdziwe zlecenia wymagają PIN-u z programu AWM.</p></form></div>
<div id="repairDetailArea" hidden><div style="margin:10px 0 16px"><button id="awmBackToVehicles" type="button" style="padding:10px 16px;border:1px solid #b8d5c5;border-radius:8px;background:#fff;color:#186542;font-weight:800;cursor:pointer">← Powrót do listy pojazdów</button></div><div class="timeline" aria-label="Etapy naprawy">
<div class="step on"><b>✔</b>Przyjęty do warsztatu</div><div class="step on"><b>🔧</b>W naprawie</div><div class="step"><b>📦</b>Oczekuje na części</div><div class="step"><b>✍</b>Zgoda na naprawę</div><div class="step"><b>🚗</b>Gotowy do wydania</div><div class="step"><b>🏁</b>Wydany klientowi</div>
</div>
<div class="section-head" id="repairSections"><h2>Szczegóły zlecenia</h2><span class="muted">Kliknij kafelek, aby rozwinąć lub zwinąć</span></div>
<div class="accordions">
<details><summary>💬 Usterka zgłoszona przez klienta</summary><div class="inner"><em>Przykład:</em> stuki w przednim zawieszeniu podczas jazdy po nierównościach.</div></details>
<details id="awmDtcReport"><summary>🧰 Raport DTC — skaner diagnostyczny</summary><div class="inner"><p><strong>Raport diagnostyczny pojazdu</strong></p><p>Status: brak podłączonego raportu. Po integracji: data skanowania, nazwa skanera, wykryte sterowniki, kody DTC, opisy, status kodów oraz raport po naprawie.</p><p><em>Wersja pokazowa — nie przedstawia rzeczywistych błędów pojazdu.</em></p></div></details>
<details><summary>🩺 Diagnoza warsztatu</summary><div class="inner"><em>Przykład:</em> zużyte tuleje wahaczy; konieczna weryfikacja po demontażu.</div></details>
<details><summary>🛠 Zakres naprawy</summary><div class="inner"><em>Przykład:</em> wymiana tulei wahaczy, kontrola zawieszenia i jazda próbna.</div></details>
<details><summary>📦 Zastosowane części</summary><div class="inner"><em>Przykład:</em> tuleja wahacza — 2 szt. × 120 zł. Docelowo lista części, numery, ilości i ceny.</div></details>
<details><summary>💰 Koszty naprawy</summary><div class="inner"><div class="cost-row"><span>Części</span><b>240 zł</b></div><div class="cost-row"><span>Robocizna</span><b>400 zł</b></div><div class="cost-row"><span>Materiały warsztatu</span><b>30 zł</b></div><div class="cost-row"><strong>Suma przykładowa</strong><strong>670 zł</strong></div><p>Rozliczenia wewnętrzne będą widoczne wyłącznie dla warsztatu.</p></div></details>
<details><summary>📅 Terminy naprawy</summary><div class="inner">Przyjęcie: 20.10.2026<br>Planowane zakończenie: 28.10.2026</div></details>
<details><summary>✅ Zgody i akceptacje</summary><div class="inner"><p>Akceptacja zakresu naprawy i przedstawionego kosztu.</p><label for="awmSignatureName"><strong>Podpis autoryzacji</strong></label><input id="awmSignatureName" type="text" placeholder="Imię i nazwisko osoby akceptującej" style="display:block;width:100%;max-width:420px;padding:10px;border:1px solid #cadbd2;border-radius:7px;margin:8px 0"><p style="margin:6px 0">Podpis klienta:</p><canvas id="awmSignatureCanvas" width="560" height="160" aria-label="Pole podpisu odręcznego" style="display:block;width:100%;max-width:560px;height:160px;touch-action:none;background:white;border:1px solid #a6c4b5;border-radius:8px"></canvas><button type="button" id="awmClearSignature" style="margin-top:8px;padding:8px 13px;cursor:pointer">Wyczyść podpis</button><p><em>Wersja demonstracyjna: podpis nie jest zapisywany ani traktowany jako prawnie wiążąca akceptacja.</em></p></div></details>
<details><summary>📝 Notatki warsztatu</summary><div class="inner">Sekcja wewnętrzna, niewidoczna dla klienta po wdrożeniu jego dostępu.</div></details>
</div></div><p class="demo-note">Ładowanie zleceń…</p>
<style>#awmDemoPinGate[hidden]{display:none!important}.awm-preview .side .awm-open-repair{background:#e7f5eb!important;color:#147045!important;border-color:#9dccb3!important;min-width:98px!important}#repairPreview article.vehicle-card[hidden]{display:none!important}#repairPreview .awm-workshop-search[hidden]{display:none!important}#repairPreview #repairDetailArea[hidden]{display:none!important}.awm-collected{display:flex;align-items:center;padding:8px;background:#e8eeec;border-radius:12px}.awm-collected .a{background:#b8c5c0;color:#294139;min-height:52px}.actions .a{min-width:110px;min-height:48px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style>
<script>
(function(){
const root=document.getElementById('repairPreview');
const cards=[...root.querySelectorAll('article.vehicle-card')];
const details=document.getElementById('repairDetailArea');
const search=root.querySelector('.awm-workshop-search');
const head=root.querySelector('.preview-head h1');
const description=root.querySelector('.preview-head .muted');
const back=document.getElementById('awmBackToVehicles');
const defaultTitle=head.textContent, defaultDescription=description.textContent;
const pinGate=document.getElementById("awmDemoPinGate"),pinInput=document.getElementById("awmDemoPinInput"),pinError=document.getElementById("awmDemoPinError");
let selectedCard=null;
pinGate.hidden=true;
function showList(){
 details.hidden=true;search.hidden=false;head.textContent=defaultTitle;description.textContent=defaultDescription;
 cards.forEach(card=>{card.hidden=false;const b=card.querySelector('.awm-open-repair');if(b){b.textContent='🔒 PIN';b.setAttribute('aria-expanded','false')}});
 const q=document.getElementById('workshopSearch');if(q){q.value=''}
 root.scrollIntoView({behavior:'smooth',block:'start'});
}
cards.forEach(card=>{
 const btn=card.querySelector('.awm-open-repair');if(!btn)return;
 function openVehicle(showDtc){
  cards.forEach(other=>{other.hidden=other!==card});
  search.hidden=true;details.hidden=false;
  head.textContent='Karta naprawy — '+card.querySelector('.vehicle-info h2').textContent.trim();
  description.textContent='Szczegóły wybranego pojazdu · wersja pokazowa';
  btn.textContent='🔓 PIN';btn.setAttribute('aria-expanded','true');
  card.insertAdjacentElement('afterend',details);
  const dtc=document.getElementById('awmDtcReport');dtc.open=Boolean(showDtc);
  root.scrollIntoView({behavior:'smooth',block:'start'});
  if(showDtc)dtc.scrollIntoView({behavior:'smooth',block:'center'});
 }
 btn.addEventListener('click',()=>{selectedCard=card;pinInput.value='';pinError.textContent='';pinGate.hidden=false;pinInput.focus()});
 card.awmShowRepair=()=>openVehicle(false);
});
back.addEventListener('click',showList);
document.getElementById('awmDemoPinCancel').addEventListener('click',()=>{pinGate.hidden=true;selectedCard=null});
document.getElementById('awmDemoPinForm').addEventListener('submit',e=>{
 e.preventDefault();
 pinError.textContent='Karty demonstracyjne są zablokowane. Dostęp do prawdziwych zleceń wymaga PIN-u zweryfikowanego przez serwer AWM.';
 pinInput.value='';return;
});
pinGate.addEventListener('keydown',e=>{if(e.key==='Escape'){pinGate.hidden=true;selectedCard=null}});

const canvas=document.getElementById('awmSignatureCanvas'), ctx=canvas.getContext('2d');
ctx.strokeStyle='#173d2a';ctx.lineWidth=2.5;ctx.lineJoin='round';ctx.lineCap='round';
let drawing=false;
function coords(e){const r=canvas.getBoundingClientRect();return {x:(e.clientX-r.left)*canvas.width/r.width,y:(e.clientY-r.top)*canvas.height/r.height}}
canvas.addEventListener('pointerdown',e=>{drawing=true;canvas.setPointerCapture(e.pointerId);const p=coords(e);ctx.beginPath();ctx.moveTo(p.x,p.y);ctx.lineTo(p.x+.01,p.y+.01);ctx.stroke()});
canvas.addEventListener('pointermove',e=>{if(!drawing)return;const p=coords(e);ctx.lineTo(p.x,p.y);ctx.stroke()});
canvas.addEventListener('pointerup',()=>drawing=false);canvas.addEventListener('pointercancel',()=>drawing=false);
document.getElementById('awmClearSignature').addEventListener('click',()=>ctx.clearRect(0,0,canvas.width,canvas.height));
})();
</script>
</section>
<div class="voice-overlay hidden" id="voiceModal" role="dialog" aria-modal="true" aria-label="Głosowy rejestrator zlecenia"><section class="panel voice-dialog" id="voiceCard" style="text-align:center;border:1px solid #b8dec9"><button type="button" class="voice-close" id="voiceClose" aria-label="Zminimalizuj rejestrator" title="Zminimalizuj rejestrator">×</button>
<h2>🎙 GŁOSOWY REJESTRATOR ZLECENIA</h2><p>Dyktuj opis zlecenia, popraw tekst i wyślij do warsztatu.</p>
<div id="voiceGate"><label for="voicePin">PIN dostępu</label><input id="voicePin" type="password" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="off" style="max-width:190px;text-align:center;font-size:23px;letter-spacing:8px"><button class="btn" type="button" id="voiceUnlock">ODBLOKUJ</button></div>
<div id="voiceEditor" class="hidden"><p id="voiceStatus" role="status">Gotowy do dyktowania.</p><button class="btn" type="button" id="voiceStart">🎤 ROZPOCZNIJ DYKTOWANIE</button> <button class="btn" type="button" id="voiceStop" disabled>ZATRZYMAJ</button><label for="voiceText" style="text-align:left;margin-top:18px">Treść zlecenia (możesz poprawić ręcznie)</label><textarea id="voiceText" maxlength="5000" style="min-height:220px" placeholder="Tutaj pojawi się rozpoznany tekst..."></textarea><button class="btn" type="button" id="voiceSend">WYŚLIJ DO PROGRAMU</button></div><p id="voiceMessage" role="status"></p>
</section></div>
</main>
<script>
const $=id=>document.getElementById(id);
async function api(url,opt){let r=await fetch(url,opt),j=await r.json().catch(()=>({}));if(!r.ok)throw Error(j.error||'Błąd połączenia');return j}

// Głosowy rejestrator zlecenia: PIN sprawdzany przez serwer, a nie w JavaScript.
let voiceRecognition=null,voiceUnlocked=false,voiceBase='';
const closeVoice=()=>{if(voiceRecognition)voiceRecognition.stop();$('voiceModal').classList.add('hidden');$('voiceOpen').focus()};
$('voiceOpen').addEventListener('click',()=>{$('voiceModal').classList.remove('hidden');$('voiceClose').focus()});
// Ten sam rejestrator dostępny także z głównego panelu Przegląd AWM.
if(window.location.hash==='#rejestrator'){window.addEventListener('load',()=>{$('voiceOpen').click()},{once:true});}
$('voiceClose').addEventListener('click',closeVoice);
$('voiceModal').addEventListener('click',e=>{if(e.target===$('voiceModal'))closeVoice()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('voiceModal').classList.contains('hidden'))closeVoice()});
$('voiceUnlock').addEventListener('click',async()=>{let pin=$('voicePin').value;$('voiceMessage').textContent='Sprawdzanie…';try{await api('/api/warsztat/voice/unlock',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin})});voiceUnlocked=true;$('voiceGate').classList.add('hidden');$('voiceEditor').classList.remove('hidden');$('voicePin').value='';$('voiceMessage').textContent='Dostęp przyznany.'}catch(e){$('voiceMessage').textContent=e.message}});
$('voiceStart').addEventListener('click',()=>{if(!voiceUnlocked)return;let R=window.SpeechRecognition||window.webkitSpeechRecognition;if(!R){$('voiceStatus').textContent='Ta przeglądarka nie obsługuje rozpoznawania mowy. Możesz wpisać tekst ręcznie lub użyć dyktowania z klawiatury.';return}if(voiceRecognition)return;voiceBase=$('voiceText').value.trim();let rec=new R();voiceRecognition=rec;rec.lang='pl-PL';rec.continuous=true;rec.interimResults=true;rec.onresult=e=>{let finalText='',interim='';for(let i=0;i<e.results.length;i++){let t=e.results[i][0].transcript;if(e.results[i].isFinal)finalText+=t+' ';else interim+=t} $('voiceText').value=[voiceBase,finalText.trim(),interim.trim()].filter(Boolean).join(' ').slice(0,5000)};rec.onerror=e=>{$('voiceStatus').textContent='Mikrofon: '+e.error};rec.onend=()=>{voiceRecognition=null;$('voiceStart').disabled=false;$('voiceStop').disabled=true};try{rec.start();$('voiceStart').disabled=true;$('voiceStop').disabled=false;$('voiceStatus').textContent='Słucham…'}catch(e){voiceRecognition=null;$('voiceStatus').textContent=e.message}});
$('voiceStop').addEventListener('click',()=>{if(voiceRecognition)voiceRecognition.stop()});
$('voiceSend').addEventListener('click',async()=>{let t=$('voiceText').value.trim();if(!t){$('voiceMessage').textContent='Najpierw wpisz lub podyktuj treść.';return}if(voiceRecognition)voiceRecognition.stop();$('voiceSend').disabled=true;try{await api('/api/warsztat/voice/submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:t})});$('voiceMessage').textContent='Opis wysłany do programu AWM.';$('voiceText').value='';closeVoice()}catch(e){$('voiceMessage').textContent=e.message}finally{$('voiceSend').disabled=false}});

</script></body></html>'''


@app.post('/api/admin/voice-pin')
def awm_admin_voice_pin():
    voice_key=os.getenv('AWM_VOICE_PIN_KEY','')
    supplied=request.headers.get('X-AWM-Voice-Key','')
    voice_authorized=bool(voice_key) and hmac.compare_digest(supplied,voice_key)
    api_authorized=(API_KEY != 'AWM-CHANGE-ME' and api_ok())
    if not (voice_authorized or api_authorized):
        return jsonify(error='Brak autoryzacji AWM'),403
    payload=request.get_json(silent=True) or {}
    pin=str(payload.get('pin',''))
    if not (4<=len(pin)<=8 and pin.isascii() and pin.isdigit()):
        return jsonify(error='PIN musi mieć od 4 do 8 cyfr.'),400
    c=db()
    try:
        c.execute('CREATE TABLE IF NOT EXISTS portal_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
        c.execute('INSERT OR REPLACE INTO portal_settings(name,value) VALUES(?,?)',('voice_pin_hash',ph(pin)))
        c.commit()
    finally:
        c.close()
    return jsonify(ok=True)

@app.post('/api/warsztat/voice/unlock')
def awm_voice_unlock():
    import time
    now=time.time()
    attempts=session.get('voice_pin_attempts',[])
    attempts=[t for t in attempts if now-t<900]
    if len(attempts)>=5:
        return jsonify(error='Zbyt wiele prób. Spróbuj ponownie za 15 minut.'),429
    payload=request.get_json(silent=True) or {}
    pin=str(payload.get('pin',''))
    c=db()
    try:
        c.execute('CREATE TABLE IF NOT EXISTS portal_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
        row=c.execute('SELECT value FROM portal_settings WHERE name=?',('voice_pin_hash',)).fetchone()
    finally:
        c.close()
    stored=row['value'] if row else ''
    fallback=os.getenv('AWM_WORKSHOP_PIN','')
    if not stored and not fallback:
        return jsonify(error='Ustaw PIN w programie AWM i kliknij ZAPISZ PIN.'),503
    valid=(4<=len(pin)<=8 and pin.isascii() and pin.isdigit() and (okp(pin,stored) if stored else hmac.compare_digest(pin,fallback)))
    if not valid:
        attempts.append(now)
        session['voice_pin_attempts']=attempts
        return jsonify(error='Nieprawidłowy PIN.'),403
    session['voice_pin_attempts']=[]
    session['voice_access_until']=now+1800
    return jsonify(ok=True)

@app.post('/api/warsztat/voice/submit')
def awm_voice_submit():
    import time
    if time.time()>session.get('voice_access_until',0):
        return jsonify(error='Sesja wygasła. Wpisz PIN ponownie.'),403
    payload=request.get_json(silent=True) or {}
    message=str(payload.get('text','')).strip()
    if not message or len(message)>5000:
        return jsonify(error='Treść musi mieć od 1 do 5000 znaków.'),400
    created=datetime.now().isoformat(timespec='seconds')
    row={'user':'Głosowy rejestrator zlecenia','text':VOICE_PREFIX+'\n'+message,'created':created,'read':0}
    try:
        sb=_persistent_messages()
        if sb:
            sb.table('portal_questions').insert(row).execute()
        else:
            c=db()
            try:
                c.execute('INSERT INTO questions(vehicle_id,user,text,created) VALUES(?,?,?,?)',(None,row['user'],row['text'],created))
                c.commit()
            finally: c.close()
    except Exception:
        return jsonify(error='Nie udało się zapisać opisu. Spróbuj ponownie.'),503
    return jsonify(ok=True)


# R21: text-only voice inbox shared by portal and desktop AWM.
VOICE_PREFIX='[AWM WARSZTAT] [ZLECENIE GŁOSOWE]'

def _voice_inbox_authorized():
    voice_key=os.getenv('AWM_VOICE_PIN_KEY','')
    supplied=request.headers.get('X-AWM-Voice-Key','')
    voice_ok=bool(voice_key) and hmac.compare_digest(supplied,voice_key)
    return voice_ok or (API_KEY != 'AWM-CHANGE-ME' and api_ok())

def _voice_rows():
    sb=_persistent_messages()
    if sb:
        result=sb.table('portal_questions').select('id,text,created').order('id',desc=True).limit(500).execute()
        return [dict(r) for r in (result.data or []) if str(r.get('text') or '').startswith(VOICE_PREFIX)]
    con=db()
    try:
        return [dict(r) for r in con.execute("SELECT id,text,created FROM questions WHERE text LIKE ? ORDER BY id DESC LIMIT 500",(VOICE_PREFIX+'%',))]
    finally: con.close()

def _voice_plain(row):
    text=str(row.get('text') or '')
    return {'id':row['id'],'created':row.get('created',''),'text':text[len(VOICE_PREFIX):].removeprefix('\\n').lstrip('\n ')}

@app.route('/api/admin/voice-notes',methods=['GET','DELETE'])
def awm_admin_voice_notes():
    if not _voice_inbox_authorized(): return jsonify(error='Brak autoryzacji AWM'),403
    if request.method=='GET':
        try:
            notes=[_voice_plain(r) for r in _voice_rows()]
            return jsonify(ok=True,notes=notes,count=len(notes))
        except Exception: return jsonify(error='Nie udało się pobrać zgłoszeń'),503
    data=request.get_json(silent=True) or {}
    try: ids=list(dict.fromkeys(int(i) for i in data.get('ids',[])))
    except (TypeError,ValueError): return jsonify(error='Nieprawidłowe identyfikatory'),400
    if len(ids)>500: return jsonify(error='Zbyt wiele zgłoszeń'),400
    try:
        existing={int(r['id']) for r in _voice_rows()}
        ids=[i for i in ids if i in existing]
        if not ids: return jsonify(ok=True,deleted=0)
        sb=_persistent_messages()
        if sb: sb.table('portal_questions').delete().in_('id',ids).execute()
        else:
            con=db()
            try:
                con.execute('DELETE FROM questions WHERE id IN ('+','.join('?'*len(ids))+')',ids)
                con.commit()
            finally: con.close()
        return jsonify(ok=True,deleted=len(ids))
    except Exception: return jsonify(error='Nie udało się usunąć zgłoszeń'),503

@app.patch('/api/admin/voice-notes/<int:note_id>')
def awm_admin_voice_note_edit(note_id):
    if not _voice_inbox_authorized(): return jsonify(error='Brak autoryzacji AWM'),403
    text=str((request.get_json(silent=True) or {}).get('text') or '').strip()
    if not text or len(text)>5000: return jsonify(error='Opis musi mieć od 1 do 5000 znaków'),400
    try:
        if note_id not in {int(r['id']) for r in _voice_rows()}:
            return jsonify(error='Nie znaleziono zgłoszenia'),404
        sb=_persistent_messages()
        if sb: sb.table('portal_questions').update({'text':VOICE_PREFIX+'\n'+text}).eq('id',note_id).execute()
        else:
            con=db()
            try:
                con.execute('UPDATE questions SET text=? WHERE id=?',(VOICE_PREFIX+'\\n'+text,note_id))
                con.commit()
            finally: con.close()
        return jsonify(ok=True)
    except Exception: return jsonify(error='Nie udało się zapisać opisu'),503

@app.get('/warsztat')
def awm_workshop_landing():
    user=session.get('user')
    if not user or user.get('role')!='admin':
        return Response('<!doctype html><html lang="pl"><meta charset="utf-8"><title>AWM WARSZTAT — dostęp chroniony</title><body style="font:16px Arial;padding:36px"><h2>AWM WARSZTAT — dostęp tylko dla zalogowanego warsztatu</h2><p>Zaloguj się na platformie jako administrator warsztatu.</p><a href="/">PRZEJDŹ DO LOGOWANIA</a></body></html>',status=403,mimetype='text/html')
    return Response(WORKSHOP_PAGE.replace('</body>','<script src="/static/workshop_live.js?v=r49-selected-tiles"></script></body>'),mimetype='text/html')

@app.get('/warsztat/zapytania')
def awm_workshop_requests_redirect():
    """Old bookmarks lead to the workshop without reading or deleting messages."""
    return Response(status=302, headers={'Location': '/warsztat'})


# AWM Mobile OTA — niezależne od aktualizacji AWM PRO.
from mobile_updates import register_mobile_updates
register_mobile_updates(app)

from access_control import install_access_control
install_access_control(app)
from desktop_presence import install_desktop_presence
install_desktop_presence(app)

if __name__ == '__main__':
    port = int(os.getenv('PORT', '10000'))
    app.run(host='0.0.0.0', port=port, debug=False)
