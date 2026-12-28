import json, os, shutil, subprocess, time, zipfile, urllib.request
from pathlib import Path

TOKEN = os.environ["9037551404:AAGyoyVsK3FDbAllRbgoyeEJDqwbSqiAl7U"]
OWNER = int(os.environ["7619622594"])
API = f"http://127.0.0.1:8081/bot{TOKEN}/"
JOBS = Path("/opt/apkbot/jobs")
OUT = Path("/var/lib/telegram-bot-api/out")  # mesti boleh dibaca server API

def call(method, **data):
    req = urllib.request.Request(API + method, json.dumps(data).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r)["result"]

def kb(*rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}

MENU = kb([("📦 Build dari ZIP", "zip"), ("🌐 Build dari URL", "url")])
BACK = kb([("◀️ Kembali", "menu")])

def cleanup():
    ids = subprocess.run(["docker", "ps", "-aq", "--filter", "name=^apk-"],
                         capture_output=True, text=True).stdout.split()
    if ids:
        subprocess.run(["docker", "rm", "-f", *ids])
    for d in JOBS.glob("*"):
        shutil.rmtree(d, ignore_errors=True)
    for f in OUT.glob("*"):
        f.unlink(missing_ok=True)
    # zip yang server API download
    for f in OUT.parent.rglob("*"):
        if f.is_file() and f.parent.name in ("documents", "temp"):
            f.unlink(missing_ok=True)
    # disk tinggal < 5 GB: buang cache dependency
    if shutil.disk_usage("/").free < 5 * 1024**3:
        subprocess.run(["docker", "volume", "rm", "-f", "apk-gradle", "apk-pub"])

def project_root(src):
    for name in ("pubspec.yaml", "gradlew"):
        found = sorted((p for p in src.rglob(name) if "build" not in p.parts),
                       key=lambda p: len(p.parts))
        if found:
            return found[0].parent
    raise RuntimeError("Tak jumpa pubspec.yaml atau gradlew")

def fetch(kind, value, job):
    src, archive = job / "src", job / "src.zip"
    if kind == "zip":
        archive = Path(call("getFile", file_id=value)["file_path"])
    elif not value.startswith(("https://", "http://")):
        raise RuntimeError("URL mesti bermula dengan http/https")
    elif value.split("?")[0].endswith(".zip"):
        urllib.request.urlretrieve(value, archive)
    else:
        subprocess.run(["git", "clone", "--depth", "1", value, str(src)],
                       check=True, timeout=600)
        return src
    with zipfile.ZipFile(archive) as z:
        z.extractall(src)
    return src

SCRIPT = r"""
set -e
mkdir -p /root/.gradle
printf 'org.gradle.jvmargs=-Xmx3g -XX:MaxMetaspaceSize=1g\norg.gradle.workers.max=2\n' > /root/.gradle/gradle.properties
rm -f local.properties android/local.properties
if [ -f pubspec.yaml ]; then
  echo '##STAGE pub get'; flutter pub get
  echo '##STAGE gradle build'; flutter build apk --release
else
  echo "sdk.dir=$ANDROID_HOME" > local.properties
  echo '##STAGE gradle build'; bash gradlew assembleRelease --no-daemon
fi
"""

def build(chat, kind, value, label):
    jid = str(int(time.time()))
    job = JOBS / jid
    job.mkdir(parents=True)
    msg = call("sendMessage", chat_id=chat, text=f"🚀 {label}\nSedia project...")["message_id"]
    def status(text):
        try:
            call("editMessageText", chat_id=chat, message_id=msg, text=f"🚀 {label}\n{text}")
        except Exception:
            pass
    log, name = job / "build.log", f"apk-{jid}"
    try:
        root = project_root(fetch(kind, value, job))
        cmd = ["docker", "run", "--rm", "--name", name, "--memory", "6g",
               "-v", f"{root}:/app", "-w", "/app",
               "-v", "apk-sdk:/opt/android-sdk",
               "-v", "apk-gradle:/root/.gradle",
               "-v", "apk-pub:/root/.pub-cache",
               "apk-builder", "bash", "-c", SCRIPT]
        start = time.time()
        with log.open("w") as f:
            p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT)
            while p.poll() is None:
                time.sleep(15)
                stages = [l[8:] for l in log.read_text(errors="ignore").splitlines()
                          if l.startswith("##STAGE ")]
                mins, secs = divmod(int(time.time() - start), 60)
                status(f"🔨 {stages[-1] if stages else 'mula'} ({mins}m {secs}s)")
                if time.time() - start > 2400:
                    subprocess.run(["docker", "rm", "-f", name])
                    p.wait()
        if p.returncode:
            raise RuntimeError("Build gagal, tengok log")
        apks = [a for a in root.rglob("*.apk") if "release" in a.name]
        if not apks:
            raise RuntimeError("Build siap tapi APK tak jumpa")
        OUT.mkdir(exist_ok=True)
        OUT.chmod(0o755)
        apk_out = OUT / f"app-{jid}.apk"
        shutil.copy(apks[0], apk_out)
        apk_out.chmod(0o644)
        status("📤 Hantar APK...")
        call("sendDocument", chat_id=chat, document=f"file://{apk_out}")
        status("✅ Siap")
    except Exception as e:
        status(f"❌ {str(e)[:500]}")
        if log.exists():
            OUT.mkdir(exist_ok=True)
            OUT.chmod(0o755)
            err = OUT / f"error-{jid}.txt"
            err.write_bytes(log.read_bytes()[-500_000:])
            err.chmod(0o644)
            call("sendDocument", chat_id=chat, document=f"file://{err}")
            err.unlink()
    finally:
        cleanup()

mode = None

def handle(u):
    global mode
    q = u.get("callback_query")
    m = q["message"] if q else u.get("message")
    user = (q or m or {}).get("from", {}).get("id")
    if user != OWNER or m["chat"]["type"] != "private":
        return
    chat = m["chat"]["id"]
    say = lambda t, k: call("sendMessage", chat_id=chat, text=t, reply_markup=k)
    if q:
        call("answerCallbackQuery", callback_query_id=q["id"])
        mode = None if q["data"] == "menu" else q["data"]
        if mode == "zip":
            say("Hantar file .zip project Flutter/Android.", BACK)
        elif mode == "url":
            say("Hantar link .zip atau link repo git.", BACK)
        else:
            say("Pilih mode build:", MENU)
    elif mode == "zip" and m.get("document", {}).get("file_name", "").lower().endswith(".zip"):
        mode = None
        build(chat, "zip", m["document"]["file_id"], m["document"]["file_name"])
    elif mode == "url" and m.get("text", "").startswith("http"):
        mode = None
        build(chat, "url", m["text"].strip(), "Build dari URL")
    else:
        say("Pilih mode build:", MENU)

cleanup()  # sisa job kalau bot restart
offset = 0
while True:
    try:
        for u in call("getUpdates", offset=offset, timeout=50):
            offset = u["update_id"] + 1
            try:
                handle(u)
            except Exception as e:
                print("handle:", e, flush=True)
    except Exception as e:
        print("poll:", e, flush=True)
        time.sleep(5)
